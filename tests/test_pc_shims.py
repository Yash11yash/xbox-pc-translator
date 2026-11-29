"""End-to-end Windows loader test for tools/build_pc_shims.py."""

import ctypes
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import build_pc_shims  # noqa: E402
from test_inspect_build import build_synthetic_pe32_plus  # noqa: E402


class PcShimsTests(unittest.TestCase):
    def test_generated_dlls_load_and_forward_on_windows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "MockXboxGame"
            game_dir.mkdir()
            shim_dir = Path(tmp) / "pc_shims"

            pe_bytes = build_synthetic_pe32_plus(
                {
                    "xaudio2_9redist.dll": ["XAudio2Create", "XAudio2XboxOnlyStub"],
                    "d3d12_xs.dll": ["D3D12CreateDevice", "D3D12XCreateDevice", "XGPUCreateDevice"],
                    "kernelx.dll": ["GetTickCount64", "XboxOnlyKernelCall"],
                    "xgameruntime.dll": ["XGameRuntimeInitialize", "XSystemGetDeviceType"],
                    "KERNEL32.dll": ["ExitProcess"],
                }
            )
            (game_dir / "MockGame.exe").write_bytes(pe_bytes)

            result = build_pc_shims.generate_pc_shims_for_game(game_dir, shim_dir)
            by_name = {d["dll"]: d for d in result["generated_dlls"]}

            self.assertIn("xaudio2_9redist.dll", by_name)
            self.assertIn("d3d12_xs.dll", by_name)
            self.assertIn("kernelx.dll", by_name)
            self.assertIn("xgameruntime.dll", by_name)
            self.assertNotIn("kernel32.dll", by_name)

            self.assertEqual(by_name["xaudio2_9redist.dll"]["forwarded_to_windows"], 1)
            self.assertEqual(by_name["xaudio2_9redist.dll"]["skipped_stubbed"], 1)
            self.assertEqual(by_name["d3d12_xs.dll"]["forwarded_to_windows"], 2)
            self.assertEqual(by_name["kernelx.dll"]["forwarded_to_windows"], 1)

            kernel32 = ctypes.WinDLL("kernel32.dll")
            kernel32.FreeLibrary.argtypes = [ctypes.c_void_p]
            kernel32.GetProcAddress.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            kernel32.GetProcAddress.restype = ctypes.c_void_p

            # Load generated DLLs via real Windows OS loader
            kx = ctypes.WinDLL(str(shim_dir / "kernelx.dll"))
            try:
                kx.GetTickCount64.restype = ctypes.c_uint64
                self.assertGreater(kx.GetTickCount64(), 0)
                kx.XboxOnlyKernelCall.restype = ctypes.c_int32
                self.assertEqual(kx.XboxOnlyKernelCall(), 0)
            finally:
                kernel32.FreeLibrary(kx._handle)

            xa_proxy = ctypes.WinDLL(str(shim_dir / "xaudio2_9redist.dll"))
            xa_sys = ctypes.WinDLL("XAudio2_9.dll")
            try:
                p_proxy = kernel32.GetProcAddress(xa_proxy._handle, b"XAudio2Create")
                p_sys = kernel32.GetProcAddress(xa_sys._handle, b"XAudio2Create")
                self.assertIsNotNone(p_proxy)
                self.assertEqual(p_proxy, p_sys)
                xa_proxy.XAudio2XboxOnlyStub.restype = ctypes.c_int32
                self.assertEqual(xa_proxy.XAudio2XboxOnlyStub(), 0)
            finally:
                kernel32.FreeLibrary(xa_proxy._handle)
                kernel32.FreeLibrary(xa_sys._handle)

            d3d_proxy = ctypes.WinDLL(str(shim_dir / "d3d12_xs.dll"))
            d3d_sys = ctypes.WinDLL("d3d12.dll")
            try:
                self.assertEqual(
                    kernel32.GetProcAddress(d3d_proxy._handle, b"D3D12CreateDevice"),
                    kernel32.GetProcAddress(d3d_sys._handle, b"D3D12CreateDevice"),
                )
                self.assertEqual(
                    kernel32.GetProcAddress(d3d_proxy._handle, b"D3D12XCreateDevice"),
                    kernel32.GetProcAddress(d3d_sys._handle, b"D3D12CreateDevice"),
                )
                d3d_proxy.XGPUCreateDevice.restype = ctypes.c_int32
                self.assertEqual(d3d_proxy.XGPUCreateDevice(), 0)
            finally:
                kernel32.FreeLibrary(d3d_proxy._handle)
                kernel32.FreeLibrary(d3d_sys._handle)

            xgr = ctypes.WinDLL(str(shim_dir / "xgameruntime.dll"))
            try:
                xgr.XSystemGetDeviceType.restype = ctypes.c_uint32
                xgr.XGameRuntimeInitialize.restype = ctypes.c_int32
                self.assertEqual(xgr.XSystemGetDeviceType(), 1)
                self.assertEqual(xgr.XGameRuntimeInitialize(), 0)
            finally:
                kernel32.FreeLibrary(xgr._handle)


if __name__ == "__main__":
    unittest.main()
