"""Unit tests for tools/inspect_build.py using a synthetic PE32+ Xbox build."""

import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import inspect_build  # noqa: E402


def build_synthetic_pe32_plus(dll_imports: dict[str, list[str]]) -> bytes:
    """Create a minimal valid PE32+ (x64) binary with an .idata import table."""
    # Section layout:
    # 0x000..0x200: headers
    # 0x200..0x1200: .idata (RVA 0x1000, raw offset 0x200, size 0x1000)
    idata_rva = 0x1000
    idata_raw = 0x200
    idata = bytearray(0x1000)

    num_dlls = len(dll_imports)
    desc_table_size = (num_dlls + 1) * 20
    cursor = desc_table_size

    descriptors = []
    for dll_name, funcs in dll_imports.items():
        # Allocate ILT and IAT (64-bit thunks, null-terminated)
        ilt_off = cursor
        cursor += (len(funcs) + 1) * 8
        iat_off = cursor
        cursor += (len(funcs) + 1) * 8

        # Write DLL name
        dll_name_off = cursor
        dll_bytes = dll_name.encode("ascii") + b"\x00"
        idata[dll_name_off : dll_name_off + len(dll_bytes)] = dll_bytes
        cursor += len(dll_bytes)

        # Write Hint/Name entries and populate ILT + IAT
        for idx, fn in enumerate(funcs):
            if cursor % 2 != 0:
                cursor += 1
            hn_off = cursor
            fn_bytes = b"\x00\x00" + fn.encode("ascii") + b"\x00"
            idata[hn_off : hn_off + len(fn_bytes)] = fn_bytes
            cursor += len(fn_bytes)

            rva = idata_rva + hn_off
            struct.pack_into("<Q", idata, ilt_off + idx * 8, rva)
            struct.pack_into("<Q", idata, iat_off + idx * 8, rva)

        descriptors.append((idata_rva + ilt_off, idata_rva + dll_name_off, idata_rva + iat_off))

    for i, (ilt_rva, name_rva, iat_rva) in enumerate(descriptors):
        struct.pack_into("<IIIII", idata, i * 20, ilt_rva, 0, 0, name_rva, iat_rva)

    buf = bytearray(idata_raw + len(idata))
    # DOS header
    buf[0:2] = b"MZ"
    pe_off = 0x80
    struct.pack_into("<I", buf, 0x3C, pe_off)

    # PE signature + COFF header
    buf[pe_off : pe_off + 4] = b"PE\x00\x00"
    opt_size = 240  # standard PE32+ with 16 data directories
    struct.pack_into("<HHIIIHH", buf, pe_off + 4, 0x8664, 1, 0, 0, 0, opt_size, 0x0022)

    # Optional Header (PE32+)
    opt_off = pe_off + 24
    struct.pack_into("<H", buf, opt_off, 0x20B)
    struct.pack_into("<I", buf, opt_off + 16, idata_rva)  # AddressOfEntryPoint
    struct.pack_into("<Q", buf, opt_off + 24, 0x140000000)  # ImageBase
    struct.pack_into("<I", buf, opt_off + 108, 16)  # NumberOfRvaAndSizes
    # Import Directory (index 1)
    struct.pack_into("<II", buf, opt_off + 112 + 8, idata_rva, desc_table_size)

    # Section Header: .idata
    sec_off = opt_off + opt_size
    buf[sec_off : sec_off + 8] = b".idata\x00\x00"
    struct.pack_into("<IIII", buf, sec_off + 8, len(idata), idata_rva, len(idata), idata_raw)
    struct.pack_into("<I", buf, sec_off + 36, 0xC0000040)

    buf[idata_raw:] = idata
    return bytes(buf)


class InspectBuildTests(unittest.TestCase):
    def test_scan_and_generate_stubs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "MockXboxGame"
            game_dir.mkdir()

            (game_dir / "MicrosoftGame.config").write_text(
                """<?xml version="1.0" encoding="utf-8"?>
<Game configVersion="1">
  <Identity Name="Mock.Title" Publisher="CN=Test" Version="1.0.0.0" />
  <TitleId>1234ABCD</TitleId>
  <ShellVisuals DefaultDisplayName="Mock Series X Title" />
  <ExecutableList>
    <Executable Name="MockGame.exe" Id="Game" TargetDeviceFamily="Scarlett" />
  </ExecutableList>
</Game>
""",
                encoding="utf-8",
            )

            pe_bytes = build_synthetic_pe32_plus(
                {
                    "d3d12_xs.dll": ["D3D12XCreateDevice", "XGPUCreateDevice"],
                    "xgameruntime.dll": ["XGameRuntimeInitialize", "XUserGetMaxUsers"],
                    "KERNEL32.dll": ["ExitProcess"],
                }
            )
            (game_dir / "MockGame.exe").write_bytes(pe_bytes)

            report = inspect_build.scan_game_path(game_dir)
            self.assertEqual(report["binaries_scanned"], 1)
            self.assertEqual(report["microsoft_game_configs"][0]["title_id"], "1234ABCD")
            self.assertEqual(
                report["summary"]["xbox_gpu_imports"]["d3d12_xs.dll"],
                ["D3D12XCreateDevice", "XGPUCreateDevice"],
            )
            self.assertEqual(
                report["summary"]["xbox_runtime_imports"]["xgameruntime.dll"],
                ["XGameRuntimeInitialize", "XUserGetMaxUsers"],
            )

            stubs_dir = Path(tmp) / "stubs"
            generated = inspect_build.generate_shim_stubs(report, stubs_dir)
            self.assertEqual(len(generated), 4)
            self.assertIn("D3D12XCreateDevice", (stubs_dir / "d3d12_xs" / "d3d12_xs.def").read_text())


if __name__ == "__main__":
    unittest.main()
