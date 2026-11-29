#!/usr/bin/env python3
"""Inspect an unencrypted Xbox Series X|S / GDK build directory on Windows.

Parses MicrosoftGame.config (if present) and PE32+ (x64) executables/DLLs to
extract standard + delay-load imports, classify Xbox-specific dependencies
(GPU/D3D12.X, GDK runtime, kernelx, audio), and optionally generate C++/.def
shim skeletons tailored to that build.
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple


IMAGE_FILE_MACHINE_AMD64 = 0x8664
PE32_PLUS_MAGIC = 0x20B
IMAGE_ORDINAL_FLAG64 = 1 << 63

# Known Xbox / GDK / graphics DLL classifications (lowercase)
XBOX_GRAPHICS_DLLS = {
    "d3d12_xs.dll",
    "d3d12_x.dll",
    "xg_xs.dll",
    "xg.dll",
    "d3d11_x.dll",
    "d3dcompiler_47.dll",
    "dxcompiler.dll",
}

XBOX_RUNTIME_DLLS = {
    "xgameruntime.dll",
    "xgameplatform.dll",
    "kernelx.dll",
    "xal.dll",
    "xcrossplatform.dll",
    "xsapi.dll",
    "xcurl.dll",
    "libhttpClient.dll".lower(),
    "party.dll",
    "playfabparty.dll",
    "xaudio2_9.dll",
    "xaudio2_9redist.dll",
    "pixruntime.dll",
    "gameinput.dll",
}

STANDARD_WIN_PREFIXES = (
    "api-ms-win-",
    "ext-ms-win-",
    "kernel32",
    "user32",
    "gdi32",
    "advapi32",
    "ole32",
    "oleaut32",
    "shell32",
    "ws2_32",
    "winhttp",
    "crypt32",
    "bcrypt",
    "ncrypt",
    "rpcrt4",
    "secur32",
    "shlwapi",
    "dbghelp",
    "vcruntime",
    "msvcp",
    "ucrtbase",
    "ntdll",
    "dxgi",
    "d3d12.dll",
    "d3d11.dll",
    "xinput",
    "mmdevapi",
    "mfplat",
    "avrt",
    "setupapi",
    "winmm",
    "version",
    "iphlpapi",
    "psapi",
    "imm32",
    "comctl32",
)


@dataclass
class SectionInfo:
    name: str
    virtual_address: int
    virtual_size: int
    raw_offset: int
    raw_size: int


@dataclass
class ImportEntry:
    dll: str
    category: str
    delay_loaded: bool
    functions: List[str] = field(default_factory=list)


@dataclass
class PeAnalysis:
    path: str
    machine: str
    is_pe32_plus: bool
    image_base: int
    entry_point_rva: int
    imports: List[ImportEntry] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


@dataclass
class GameConfigInfo:
    config_path: str
    title_id: Optional[str] = None
    identity_name: Optional[str] = None
    display_name: Optional[str] = None
    executables: List[Dict[str, str]] = field(default_factory=list)
    virtual_machine_hints: List[str] = field(default_factory=list)


def classify_dll(dll_name: str) -> str:
    low = dll_name.lower()
    if low in XBOX_GRAPHICS_DLLS:
        return "xbox_gpu"
    if low in XBOX_RUNTIME_DLLS or low.startswith(("xgame", "xuser", "xbl", "kernelx")):
        return "xbox_runtime"
    if any(low.startswith(prefix) for prefix in STANDARD_WIN_PREFIXES):
        return "windows_pc"
    return "local_or_other"


def read_cstr(data: bytes, offset: int, max_len: int = 512) -> str:
    if offset < 0 or offset >= len(data):
        return ""
    end = data.find(b"\x00", offset, min(len(data), offset + max_len))
    if end == -1:
        end = min(len(data), offset + max_len)
    return data[offset:end].decode("ascii", errors="replace")


def rva_to_offset(rva: int, sections: List[SectionInfo]) -> Optional[int]:
    if rva == 0:
        return None
    for sec in sections:
        span = max(sec.virtual_size, sec.raw_size)
        if sec.virtual_address <= rva < sec.virtual_address + span:
            file_off = sec.raw_offset + (rva - sec.virtual_address)
            if file_off < sec.raw_offset + sec.raw_size:
                return file_off
    return None


def _read_thunk_list_64(
    data: bytes, table_rva: int, sections: List[SectionInfo]
) -> List[str]:
    funcs: List[str] = []
    off = rva_to_offset(table_rva, sections)
    if off is None:
        return funcs

    while off + 8 <= len(data):
        thunk = struct.unpack_from("<Q", data, off)[0]
        off += 8
        if thunk == 0:
            break
        if thunk & IMAGE_ORDINAL_FLAG64:
            ordinal = thunk & 0xFFFF
            funcs.append(f"Ordinal#{ordinal}")
        else:
            hint_name_off = rva_to_offset(thunk & 0x7FFFFFFF, sections)
            if hint_name_off is not None and hint_name_off + 2 < len(data):
                name = read_cstr(data, hint_name_off + 2)
                if name:
                    funcs.append(name)
            else:
                funcs.append(f"UnknownRVA#0x{thunk:x}")
    return funcs


def parse_pe32_plus(file_path: Path) -> PeAnalysis:
    data = file_path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        return PeAnalysis(str(file_path), "unknown", False, 0, 0, errors=["Not an MZ executable"])

    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_off + 24 > len(data) or data[pe_off : pe_off + 4] != b"PE\x00\x00":
        return PeAnalysis(str(file_path), "unknown", False, 0, 0, errors=["Missing PE signature (possibly encrypted/packed)"])

    machine, num_sections, _, _, _, opt_size, _ = struct.unpack_from("<HHIIIHH", data, pe_off + 4)
    machine_str = "x64 (AMD64)" if machine == IMAGE_FILE_MACHINE_AMD64 else f"0x{machine:04x}"

    opt_off = pe_off + 24
    if opt_off + opt_size > len(data) or opt_size < 112:
        return PeAnalysis(str(file_path), machine_str, False, 0, 0, errors=["Truncated Optional Header"])

    magic = struct.unpack_from("<H", data, opt_off)[0]
    if magic != PE32_PLUS_MAGIC:
        return PeAnalysis(str(file_path), machine_str, False, 0, 0, errors=[f"Not PE32+ (magic=0x{magic:04x})"])

    entry_rva = struct.unpack_from("<I", data, opt_off + 16)[0]
    image_base = struct.unpack_from("<Q", data, opt_off + 24)[0]
    num_rva_and_sizes = struct.unpack_from("<I", data, opt_off + 108)[0]

    data_dirs: List[Tuple[int, int]] = []
    dd_off = opt_off + 112
    for i in range(min(num_rva_and_sizes, 16)):
        if dd_off + (i + 1) * 8 <= opt_off + opt_size:
            rva, size = struct.unpack_from("<II", data, dd_off + i * 8)
            data_dirs.append((rva, size))

    sec_off = opt_off + opt_size
    sections: List[SectionInfo] = []
    for i in range(num_sections):
        cur = sec_off + i * 40
        if cur + 40 > len(data):
            break
        raw_name = data[cur : cur + 8].split(b"\x00", 1)[0].decode("ascii", errors="replace")
        vsize, vaddr, rsize, roff = struct.unpack_from("<IIII", data, cur + 8)
        sections.append(SectionInfo(raw_name, vaddr, vsize, roff, rsize))

    analysis = PeAnalysis(
        path=str(file_path),
        machine=machine_str,
        is_pe32_plus=True,
        image_base=image_base,
        entry_point_rva=entry_rva,
    )

    # Standard Import Directory (index 1)
    if len(data_dirs) > 1 and data_dirs[1][0] != 0:
        imp_off = rva_to_offset(data_dirs[1][0], sections)
        while imp_off is not None and imp_off + 20 <= len(data):
            orig_first_thunk, _, _, name_rva, first_thunk = struct.unpack_from("<IIIII", data, imp_off)
            imp_off += 20
            if orig_first_thunk == 0 and name_rva == 0 and first_thunk == 0:
                break
            name_off = rva_to_offset(name_rva, sections)
            dll_name = read_cstr(data, name_off) if name_off is not None else f"UnknownDLL@0x{name_rva:x}"
            thunk_rva = orig_first_thunk if orig_first_thunk != 0 else first_thunk
            funcs = _read_thunk_list_64(data, thunk_rva, sections)
            analysis.imports.append(
                ImportEntry(
                    dll=dll_name,
                    category=classify_dll(dll_name),
                    delay_loaded=False,
                    functions=funcs,
                )
            )

    # Delay-Load Import Directory (index 13)
    if len(data_dirs) > 13 and data_dirs[13][0] != 0:
        d_off = rva_to_offset(data_dirs[13][0], sections)
        while d_off is not None and d_off + 32 <= len(data):
            attrs, dll_name_rva, _, _, int_rva, _, _, _ = struct.unpack_from("<IIIIIIII", data, d_off)
            d_off += 32
            if attrs == 0 and dll_name_rva == 0 and int_rva == 0:
                break
            # attrs & 1 means RVA-based (standard PE32+); otherwise VA-based
            if (attrs & 1) == 0 and dll_name_rva >= image_base:
                dll_name_rva -= image_base
                int_rva -= image_base
            name_off = rva_to_offset(dll_name_rva, sections)
            dll_name = read_cstr(data, name_off) if name_off is not None else f"UnknownDelayDLL@0x{dll_name_rva:x}"
            funcs = _read_thunk_list_64(data, int_rva, sections)
            analysis.imports.append(
                ImportEntry(
                    dll=dll_name,
                    category=classify_dll(dll_name),
                    delay_loaded=True,
                    functions=funcs,
                )
            )

    return analysis


def parse_microsoft_game_config(config_path: Path) -> GameConfigInfo:
    info = GameConfigInfo(config_path=str(config_path))
    try:
        tree = ET.parse(config_path)
        root = tree.getroot()
    except ET.ParseError:
        return info

    def strip_ns(tag: str) -> str:
        return tag.split("}", 1)[-1]

    for elem in root.iter():
        tag = strip_ns(elem.tag)
        if tag == "TitleId" and elem.text:
            info.title_id = elem.text.strip()
        elif tag == "Identity":
            info.identity_name = elem.attrib.get("Name")
        elif tag == "ShellVisuals":
            info.display_name = elem.attrib.get("DefaultDisplayName") or info.display_name
        elif tag == "Executable":
            exe_name = elem.attrib.get("Name")
            if exe_name:
                info.executables.append(
                    {
                        "name": exe_name,
                        "id": elem.attrib.get("Id", ""),
                        "target_device_family": elem.attrib.get("TargetDeviceFamily", ""),
                    }
                )
        elif tag == "VirtualMachine":
            if elem.attrib:
                info.virtual_machine_hints.append(json.dumps(elem.attrib))

    return info


def scan_game_path(game_path: Path) -> Dict[str, object]:
    if not game_path.exists() or not game_path.is_dir():
        raise FileNotFoundError(f"Game path does not exist or is not a directory: {game_path}")

    config_files = list(game_path.rglob("MicrosoftGame.config"))
    game_configs = [asdict(parse_microsoft_game_config(p)) for p in config_files]

    pe_files: List[Path] = []
    for root, _, files in os.walk(game_path):
        for f in files:
            low = f.lower()
            if low.endswith((".exe", ".dll")):
                pe_files.append(Path(root) / f)

    analyses = [parse_pe32_plus(p) for p in sorted(pe_files)]

    # Aggregate unique Xbox imports across all binaries
    xbox_gpu_map: Dict[str, set] = {}
    xbox_runtime_map: Dict[str, set] = {}
    for pe in analyses:
        for imp in pe.imports:
            target = None
            if imp.category == "xbox_gpu":
                target = xbox_gpu_map
            elif imp.category == "xbox_runtime":
                target = xbox_runtime_map
            if target is not None:
                target.setdefault(imp.dll.lower(), set()).update(imp.functions)

    return {
        "game_path": str(game_path),
        "microsoft_game_configs": game_configs,
        "binaries_scanned": len(analyses),
        "binaries": [asdict(a) for a in analyses],
        "summary": {
            "xbox_gpu_imports": {k: sorted(v) for k, v in sorted(xbox_gpu_map.items())},
            "xbox_runtime_imports": {k: sorted(v) for k, v in sorted(xbox_runtime_map.items())},
        },
    }


def generate_shim_stubs(report: Dict[str, object], out_dir: Path) -> List[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    generated: List[Path] = []

    combined: Dict[str, List[str]] = {}
    summary = report["summary"]
    for group in ("xbox_gpu_imports", "xbox_runtime_imports"):
        for dll, funcs in summary[group].items():
            combined[dll] = funcs

    for dll_name, funcs in combined.items():
        stem = Path(dll_name).stem
        dll_dir = out_dir / stem
        dll_dir.mkdir(parents=True, exist_ok=True)

        def_path = dll_dir / f"{stem}.def"
        cpp_path = dll_dir / f"{stem}_stubs.cpp"

        def_lines = [f"LIBRARY {stem}", "EXPORTS"]
        cpp_lines = [
            f"// Auto-generated stub skeleton for {dll_name}",
            "#include <windows.h>",
            "#include <cstdio>",
            "",
            f'static void LogStub(const char* fn) {{ OutputDebugStringA("[XBOX-SHIM] "); OutputDebugStringA(fn); OutputDebugStringA("\\n"); }}',
            "",
            'extern "C" {',
        ]

        for fn in funcs:
            if fn.startswith("Ordinal#"):
                ord_num = fn.split("#", 1)[1]
                safe_name = f"Stub_Ordinal_{ord_num}"
                def_lines.append(f"    {safe_name} @{ord_num} NONAME")
            elif fn.startswith("Unknown"):
                continue
            else:
                safe_name = fn
                def_lines.append(f"    {safe_name}")

            cpp_lines.append(
                f'__int64 __stdcall {safe_name}() {{ LogStub("{dll_name}!{fn}"); return 0; }}'
            )

        cpp_lines.append('} // extern "C"')

        def_path.write_text("\n".join(def_lines) + "\n", encoding="utf-8")
        cpp_path.write_text("\n".join(cpp_lines) + "\n", encoding="utf-8")
        generated.extend([def_path, cpp_path])

    return generated


def print_human_report(report: Dict[str, object]) -> None:
    print(f"=== Xbox Build Inspection: {report['game_path']} ===")
    configs = report["microsoft_game_configs"]
    if configs:
        for cfg in configs:
            print(f"\n[MicrosoftGame.config] {cfg['config_path']}")
            print(f"  Display Name : {cfg['display_name']}")
            print(f"  Title ID     : {cfg['title_id']}")
            print(f"  Identity     : {cfg['identity_name']}")
            for exe in cfg["executables"]:
                print(f"  Executable   : {exe['name']} (Target={exe['target_device_family']})")
    else:
        print("\n[MicrosoftGame.config] Not found in directory.")

    summary = report["summary"]
    print(f"\nBinaries scanned: {report['binaries_scanned']}")

    print("\n--- Xbox GPU / Graphics Imports (Need D3D12.X -> PC D3D12 Translation) ---")
    if summary["xbox_gpu_imports"]:
        for dll, funcs in summary["xbox_gpu_imports"].items():
            print(f"  {dll} ({len(funcs)} imports): {', '.join(funcs[:15])}{' ...' if len(funcs) > 15 else ''}")
    else:
        print("  None detected (or binaries are encrypted/packed).")

    print("\n--- Xbox Runtime / OS Imports (Need GDK / KernelX Shims) ---")
    if summary["xbox_runtime_imports"]:
        for dll, funcs in summary["xbox_runtime_imports"].items():
            print(f"  {dll} ({len(funcs)} imports): {', '.join(funcs[:15])}{' ...' if len(funcs) > 15 else ''}")
    else:
        print("  None detected.")

    for b in report["binaries"]:
        if b["errors"]:
            print(f"\n[Warning] {b['path']}: {'; '.join(b['errors'])}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect an unencrypted Xbox Series X|S / GDK build.")
    parser.add_argument("--game-path", required=True, help="Path to the unpacked/unencrypted game build directory")
    parser.add_argument("--json-out", help="Optional path to write full JSON inspection report")
    parser.add_argument("--generate-stubs", help="Optional directory to emit .def and C++ stub skeletons")
    args = parser.parse_args()

    try:
        report = scan_game_path(Path(args.game_path))
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print_human_report(report)

    if args.json_out:
        out_json = Path(args.json_out)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\nWrote JSON report: {out_json}")

    if args.generate_stubs:
        files = generate_shim_stubs(report, Path(args.generate_stubs))
        print(f"\nGenerated {len(files)} stub/export files in: {args.generate_stubs}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
