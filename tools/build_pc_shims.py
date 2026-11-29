#!/usr/bin/env python3
"""Generate 64-bit Windows proxy/forwarder/skip DLLs for an Xbox game path.

For every Xbox or missing DLL that the game imports (such as d3d12_xs.dll,
xaudio2_9redist.dll, kernelx.dll, xgameruntime.dll), this tool:
  1. Reads the actual exports of matching Windows PC System32 DLLs
     (d3d12.dll, XAudio2_9.dll, kernel32.dll, dxgi.dll, XInput1_4.dll, etc.).
  2. Emits a valid PE32+ x64 DLL containing:
     - Native PE export forwarders (e.g. "XAUDIO2_9.XAudio2Create",
       "D3D12.D3D12CreateDevice", "KERNEL32.VirtualAlloc") whenever a matching
       Windows PC function exists.
     - Safe x86-64 machine-code stubs (returning S_OK=0 or configurable value)
       for Xbox-only APIs so the executable does not fail to start with
       "DLL not found" or "Entry Point Not Found".
"""

from __future__ import annotations

import argparse
import os
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inspect_build  # noqa: E402


# Map Xbox/redist DLL names (lowercase) -> ordered list of Windows System32 DLLs to forward to.
DLL_FORWARD_TARGETS: Dict[str, List[str]] = {
    "d3d12_xs.dll": ["d3d12.dll", "dxgi.dll"],
    "d3d12_x.dll": ["d3d12.dll", "dxgi.dll"],
    "xaudio2_9redist.dll": ["XAudio2_9.dll"],
    "xaudio2_9.dll": ["XAudio2_9.dll"],
    "xaudio2_8.dll": ["XAudio2_9.dll"],
    "kernelx.dll": ["kernel32.dll", "kernelbase.dll"],
    "xgameruntime.dll": ["kernel32.dll"],
    "xgameplatform.dll": ["kernel32.dll"],
    "gameinput.dll": ["XInput1_4.dll"],
    "xinputuap.dll": ["XInput1_4.dll"],
    "xcurl.dll": ["winhttp.dll"],
}

# Explicit function-level forward overrides: (xbox_dll_lower, func_name) -> "PCDLL.FuncName"
EXPLICIT_FORWARDS: Dict[Tuple[str, str], str] = {
    ("d3d12_xs.dll", "D3D12XCreateDevice"): "D3D12.D3D12CreateDevice",
    ("d3d12_x.dll", "D3D12XCreateDevice"): "D3D12.D3D12CreateDevice",
    ("xaudio2_9redist.dll", "XAudio2CreateWithVersionInfo"): "XAUDIO2_9.XAudio2Create",
}

# Explicit integer return values for stubbed Xbox-only functions (default is 0 / S_OK).
STUB_RETURN_OVERRIDES: Dict[str, int] = {
    "XSystemGetDeviceType": 1,  # XSystemDeviceType::Pc
    "XUserGetMaxUsers": 0,      # S_OK
    "XGameRuntimeInitialize": 0,
}

# System DLLs that Windows already provides — never generate proxies for these.
SYSTEM_PROTECTED_DLLS = {
    "kernel32.dll",
    "kernelbase.dll",
    "ntdll.dll",
    "user32.dll",
    "gdi32.dll",
    "advapi32.dll",
    "shell32.dll",
    "ole32.dll",
    "oleaut32.dll",
    "ws2_32.dll",
    "winhttp.dll",
    "d3d12.dll",
    "d3d11.dll",
    "dxgi.dll",
    "xinput1_4.dll",
    "ucrtbase.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "msvcp140.dll",
}


def read_pe_exports(dll_path: Path) -> Set[str]:
    """Read exported symbol names from a System32 PE32+ DLL."""
    if not dll_path.exists():
        return set()
    data = dll_path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        return set()
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_off + 24 > len(data) or data[pe_off : pe_off + 4] != b"PE\x00\x00":
        return set()

    _, num_sections, _, _, _, opt_size, _ = struct.unpack_from("<HHIIIHH", data, pe_off + 4)
    opt_off = pe_off + 24
    if opt_off + 120 > len(data):
        return set()
    magic = struct.unpack_from("<H", data, opt_off)[0]
    dd_off = opt_off + (112 if magic == 0x20B else 96)
    export_rva, export_size = struct.unpack_from("<II", data, dd_off)
    if export_rva == 0 or export_size == 0:
        return set()

    sec_off = opt_off + opt_size
    sections: List[inspect_build.SectionInfo] = []
    for i in range(num_sections):
        cur = sec_off + i * 40
        if cur + 40 > len(data):
            break
        raw_name = data[cur : cur + 8].split(b"\x00", 1)[0].decode("ascii", errors="replace")
        vsize, vaddr, rsize, roff = struct.unpack_from("<IIII", data, cur + 8)
        sections.append(inspect_build.SectionInfo(raw_name, vaddr, vsize, roff, rsize))

    exp_off = inspect_build.rva_to_offset(export_rva, sections)
    if exp_off is None or exp_off + 40 > len(data):
        return set()

    num_names = struct.unpack_from("<I", data, exp_off + 24)[0]
    addr_names_rva = struct.unpack_from("<I", data, exp_off + 32)[0]
    names_off = inspect_build.rva_to_offset(addr_names_rva, sections)
    if names_off is None:
        return set()

    exports: Set[str] = set()
    for i in range(num_names):
        if names_off + (i + 1) * 4 > len(data):
            break
        name_rva = struct.unpack_from("<I", data, names_off + i * 4)[0]
        str_off = inspect_build.rva_to_offset(name_rva, sections)
        if str_off is not None:
            sym = inspect_build.read_cstr(data, str_off)
            if sym:
                exports.add(sym)
    return exports


@dataclass
class ExportSpec:
    name: Optional[str]
    ordinal: Optional[int] = None
    forward_to: Optional[str] = None
    stub_return: int = 0


def _align_up(val: int, align: int) -> int:
    return (val + align - 1) // align * align


def build_pe32_plus_dll(dll_name: str, exports: List[ExportSpec]) -> bytes:
    """Assemble a minimal, valid 64-bit Windows PE32+ DLL in pure Python."""
    # Assign ordinals cleanly: preserve explicit ordinals, fill remaining sequentially.
    used_ordinals = {e.ordinal for e in exports if e.ordinal is not None}
    next_ord = 1
    resolved: List[Tuple[int, ExportSpec]] = []
    for exp in exports:
        if exp.ordinal is not None:
            ord_val = exp.ordinal
        else:
            while next_ord in used_ordinals:
                next_ord += 1
            ord_val = next_ord
            used_ordinals.add(ord_val)
            next_ord += 1
        resolved.append((ord_val, exp))

    min_ord = min((o for o, _ in resolved), default=1)
    max_ord = max((o for o, _ in resolved), default=1)
    num_funcs = (max_ord - min_ord + 1) if resolved else 0

    # --- Build .text section (RVA 0x1000) ---
    text_rva = 0x1000
    text_buf = bytearray()

    # Entry point DllMain -> mov eax, 1; ret
    dll_main_rva = text_rva + len(text_buf)
    text_buf.extend(b"\xB8\x01\x00\x00\x00\xC3")

    # Deduplicated stub code generators keyed by 32-bit return value
    stub_rvas: Dict[int, int] = {}
    for _, exp in resolved:
        if exp.forward_to is None and exp.stub_return not in stub_rvas:
            stub_rvas[exp.stub_return] = text_rva + len(text_buf)
            if exp.stub_return == 0:
                text_buf.extend(b"\x31\xC0\xC3")  # xor eax, eax; ret
            else:
                text_buf.extend(b"\xB8" + struct.pack("<i", exp.stub_return) + b"\xC3")

    text_vsize = max(len(text_buf), 1)
    text_raw = bytes(text_buf).ljust(_align_up(text_vsize, 0x200), b"\x00")

    # --- Build .edata section ---
    edata_rva = text_rva + _align_up(text_vsize, 0x1000)
    named_items = sorted(
        [(ord_val, exp) for ord_val, exp in resolved if exp.name],
        key=lambda item: item[1].name.encode("ascii"),  # Required for Windows binary search
    )
    num_names = len(named_items)

    # Layout inside .edata:
    # 0..40: IMAGE_EXPORT_DIRECTORY
    # eat_off: uint32[num_funcs] (AddressOfFunctions)
    # ent_off: uint32[num_names] (AddressOfNames)
    # eot_off: uint16[num_names] (AddressOfNameOrdinals)
    # strings: dll_name\0, export names\0, forwarder strings\0
    eat_off = 40
    ent_off = eat_off + num_funcs * 4
    eot_off = ent_off + num_names * 4
    str_cursor = eot_off + num_names * 2

    str_blobs = bytearray()

    def alloc_str(s: str) -> int:
        nonlocal str_cursor
        rva = edata_rva + str_cursor + len(str_blobs)
        str_blobs.extend(s.encode("ascii") + b"\x00")
        return rva

    dll_name_rva = alloc_str(dll_name)
    name_rvas = [alloc_str(exp.name) for _, exp in named_items]  # type: ignore[arg-type]

    eat = [0] * num_funcs
    for ord_val, exp in resolved:
        idx = ord_val - min_ord
        if exp.forward_to is not None:
            eat[idx] = alloc_str(exp.forward_to)
        else:
            eat[idx] = stub_rvas[exp.stub_return]

    edata_buf = bytearray(str_cursor + len(str_blobs))
    struct.pack_into(
        "<IIHHIIIIIII",
        edata_buf,
        0,
        0,                  # Characteristics
        0,                  # TimeDateStamp
        0,                  # MajorVersion
        0,                  # MinorVersion
        dll_name_rva,       # Name
        min_ord,            # Base
        num_funcs,          # NumberOfFunctions
        num_names,          # NumberOfNames
        edata_rva + eat_off if num_funcs else 0,
        edata_rva + ent_off if num_names else 0,
        edata_rva + eot_off if num_names else 0,
    )

    for i, fn_rva in enumerate(eat):
        struct.pack_into("<I", edata_buf, eat_off + i * 4, fn_rva)
    for i, n_rva in enumerate(name_rvas):
        struct.pack_into("<I", edata_buf, ent_off + i * 4, n_rva)
    for i, (ord_val, _) in enumerate(named_items):
        struct.pack_into("<H", edata_buf, eot_off + i * 2, ord_val - min_ord)

    edata_buf[str_cursor:] = str_blobs
    edata_vsize = len(edata_buf)
    edata_raw = bytes(edata_buf).ljust(_align_up(edata_vsize, 0x200), b"\x00")

    # --- Assemble PE Headers ---
    headers_size = 0x400
    text_raw_off = headers_size
    edata_raw_off = text_raw_off + len(text_raw)
    size_of_image = edata_rva + _align_up(edata_vsize, 0x1000)

    hdr = bytearray(headers_size)
    hdr[0:2] = b"MZ"
    pe_off = 0x80
    struct.pack_into("<I", hdr, 0x3C, pe_off)

    hdr[pe_off : pe_off + 4] = b"PE\x00\x00"
    opt_size = 240
    # Characteristics: EXECUTABLE_IMAGE (0x0002) | LARGE_ADDRESS_AWARE (0x0020) | DLL (0x2000)
    struct.pack_into("<HHIIIHH", hdr, pe_off + 4, 0x8664, 2, 0, 0, 0, opt_size, 0x2022)

    opt_off = pe_off + 24
    struct.pack_into("<HBB", hdr, opt_off, 0x20B, 14, 0)
    struct.pack_into("<III", hdr, opt_off + 4, len(text_raw), len(edata_raw), 0)
    struct.pack_into("<II", hdr, opt_off + 16, dll_main_rva, text_rva)
    struct.pack_into("<QII", hdr, opt_off + 24, 0x180000000, 0x1000, 0x200)
    struct.pack_into("<HHHHHH", hdr, opt_off + 40, 6, 0, 0, 0, 6, 0)
    struct.pack_into("<IIII", hdr, opt_off + 56, size_of_image, headers_size, 0, 3)
    # DllCharacteristics: HIGH_ENTROPY_VA | DYNAMIC_BASE | NX_COMPAT (0x0160)
    struct.pack_into("<H", hdr, opt_off + 70, 0x0160)
    struct.pack_into("<QQQQ", hdr, opt_off + 72, 0x100000, 0x1000, 0x100000, 0x1000)
    struct.pack_into("<II", hdr, opt_off + 104, 0, 16)
    # DataDirectory[0]: Export Table
    struct.pack_into("<II", hdr, opt_off + 112, edata_rva, edata_vsize)

    # Section Headers
    sec_off = opt_off + opt_size
    hdr[sec_off : sec_off + 8] = b".text\x00\x00\x00"
    struct.pack_into("<IIIIII", hdr, sec_off + 8, text_vsize, text_rva, len(text_raw), text_raw_off, 0, 0)
    struct.pack_into("<I", hdr, sec_off + 36, 0x60000020)

    sec2 = sec_off + 40
    hdr[sec2 : sec2 + 8] = b".edata\x00\x00"
    struct.pack_into("<IIIIII", hdr, sec2 + 8, edata_vsize, edata_rva, len(edata_raw), edata_raw_off, 0, 0)
    struct.pack_into("<I", hdr, sec2 + 36, 0x40000040)

    return bytes(hdr) + text_raw + edata_raw


class SystemExportIndex:
    """Lazy cache of real exports inside C:\\Windows\\System32."""

    def __init__(self) -> None:
        self._sys32 = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32"
        self._cache: Dict[str, Set[str]] = {}

    def get_exports(self, dll_name: str) -> Set[str]:
        low = dll_name.lower()
        if low not in self._cache:
            self._cache[low] = read_pe_exports(self._sys32 / dll_name)
        return self._cache[low]

    def resolve_forward(self, source_dll_lower: str, func_name: str) -> Optional[str]:
        override = EXPLICIT_FORWARDS.get((source_dll_lower, func_name))
        if override:
            target_dll, target_fn = override.split(".", 1)
            if target_fn in self.get_exports(f"{target_dll}.dll"):
                return override

        for candidate in DLL_FORWARD_TARGETS.get(source_dll_lower, []):
            if func_name in self.get_exports(candidate):
                stem = Path(candidate).stem.upper()
                return f"{stem}.{func_name}"
        return None


def generate_pc_shims_for_game(
    game_path: Path,
    out_dir: Path,
    include_local_missing_only: bool = True,
) -> Dict[str, object]:
    """Scan game_path and build PC forwarder/skip DLLs for all missing Xbox/non-system imports."""
    report = inspect_build.scan_game_path(game_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    sys_index = SystemExportIndex()

    existing_local_dlls = {p.name.lower() for p in game_path.rglob("*.dll")}
    # Collect all imported functions per non-system DLL across all scanned binaries.
    needed: Dict[str, Set[str]] = {}
    for binary in report["binaries"]:
        for imp in binary["imports"]:
            dll_low = imp["dll"].lower()
            if dll_low in SYSTEM_PROTECTED_DLLS or dll_low.startswith(("api-ms-win-", "ext-ms-win-")):
                continue
            if include_local_missing_only and dll_low in existing_local_dlls:
                continue
            # Also skip if it already exists inside Windows System32 (unless explicitly Xbox-mapped).
            if dll_low not in DLL_FORWARD_TARGETS and (Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / dll_low).exists():
                continue
            needed.setdefault(dll_low, set()).update(imp["functions"])

    generated_summary: List[Dict[str, object]] = []
    for dll_low, funcs in sorted(needed.items()):
        specs: List[ExportSpec] = []
        forwarded_count = 0
        stubbed_count = 0

        for fn in sorted(funcs):
            if fn.startswith("Ordinal#"):
                ord_num = int(fn.split("#", 1)[1])
                specs.append(ExportSpec(name=None, ordinal=ord_num, stub_return=0))
                stubbed_count += 1
            elif fn.startswith("Unknown"):
                continue
            else:
                fwd = sys_index.resolve_forward(dll_low, fn)
                if fwd is not None:
                    forwarded_count += 1
                    specs.append(ExportSpec(name=fn, forward_to=fwd))
                else:
                    stubbed_count += 1
                    specs.append(
                        ExportSpec(
                            name=fn,
                            stub_return=STUB_RETURN_OVERRIDES.get(fn, 0),
                        )
                    )

        dll_bytes = build_pe32_plus_dll(dll_low, specs)
        out_path = out_dir / dll_low
        out_path.write_bytes(dll_bytes)
        generated_summary.append(
            {
                "dll": dll_low,
                "path": str(out_path),
                "forwarded_to_windows": forwarded_count,
                "skipped_stubbed": stubbed_count,
            }
        )

    return {
        "game_path": str(game_path),
        "out_dir": str(out_dir),
        "generated_dlls": generated_summary,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build 64-bit Windows PC forwarder & skip-stub DLLs for an Xbox game build."
    )
    parser.add_argument("--game-path", required=True, help="Path to the unencrypted game build directory")
    parser.add_argument(
        "--out-dir",
        help="Output folder for generated DLLs (default: <game-path>\\.xbox_pc_data\\pc_shims)",
    )
    args = parser.parse_args()

    game_path = Path(args.game_path).resolve()
    out_dir = Path(args.out_dir).resolve() if args.out_dir else game_path / ".xbox_pc_data" / "pc_shims"

    result = generate_pc_shims_for_game(game_path, out_dir)
    print(f"=== Generated PC Forwarder/Skip DLLs in {result['out_dir']} ===")
    if not result["generated_dlls"]:
        print("No missing Xbox/non-system DLL imports found.")
    for item in result["generated_dlls"]:
        print(
            f"  - {item['dll']}: {item['forwarded_to_windows']} forwarded to Windows PC, "
            f"{item['skipped_stubbed']} Xbox-only calls skipped/stubbed"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
