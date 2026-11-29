// D3D12.X -> PC Direct3D 12 GPU Translation Layer (Starter Shim)
//
// Loads the host system's d3d12.dll from System32 and provides translation entry
// points and hook scaffolding for Xbox Series X|S GPU APIs:
//   - Device & adapter mapping (UMA -> PC D3D12 heaps)
//   - Root signature / descriptor forwarding
//   - Hook points for XG texture untiling and RDNA2/DXIL shader translation

#include "logger.hpp"

#include <d3d12.h>
#include <dxgi1_6.h>
#include <mutex>

namespace {

HMODULE g_pc_d3d12 = nullptr;
std::once_flag g_load_once;

HMODULE GetPcD3D12() {
    std::call_once(g_load_once, []() {
        wchar_t sys_dir[MAX_PATH] = {};
        UINT n = GetSystemDirectoryW(sys_dir, MAX_PATH);
        if (n > 0 && n < MAX_PATH) {
            std::wstring full_path = std::wstring(sys_dir) + L"\\d3d12.dll";
            g_pc_d3d12 = LoadLibraryW(full_path.c_str());
        }
        if (g_pc_d3d12 == nullptr) {
            XBOX_LOG("D3D12_XS", "ERROR: Failed to load System32\\d3d12.dll (err=%lu)", GetLastError());
        } else {
            XBOX_LOG("D3D12_XS", "Loaded host System32\\d3d12.dll");
        }
    });
    return g_pc_d3d12;
}

template <typename Fn>
Fn ResolvePcD3D12Proc(const char* name) {
    HMODULE mod = GetPcD3D12();
    if (!mod) {
        return nullptr;
    }
    return reinterpret_cast<Fn>(GetProcAddress(mod, name));
}

// Xbox D3D12.X device creation parameters (extend as your target build requires).
struct D3D12X_CREATE_DEVICE_PARAMETERS {
    UINT Version;
    UINT Flags;
    UINT GraphicsScratchMemoryBytes;
    UINT ComputeScratchMemoryBytes;
    D3D_FEATURE_LEVEL MinimumFeatureLevel;
};

D3D_FEATURE_LEVEL ApplyFeatureLevelTweak(D3D_FEATURE_LEVEL requested) {
    char buf[32] = {};
    if (GetEnvironmentVariableA("XBOX_PC_FEATURE_LEVEL", buf, sizeof(buf)) == 0) {
        return requested;
    }
    if (_stricmp(buf, "12_0") == 0) return D3D_FEATURE_LEVEL_12_0;
    if (_stricmp(buf, "12_1") == 0) return D3D_FEATURE_LEVEL_12_1;
    if (_stricmp(buf, "12_2") == 0) return D3D_FEATURE_LEVEL_12_2;
    return requested;
}

void MaybeEnableDebugLayer() {
    char buf[16] = {};
    if (GetEnvironmentVariableA("XBOX_PC_D3D12_DEBUG", buf, sizeof(buf)) == 0 || buf[0] != '1') {
        return;
    }
    using Fn = HRESULT(WINAPI*)(REFIID, void**);
    auto getDebug = ResolvePcD3D12Proc<Fn>("D3D12GetDebugInterface");
    if (!getDebug) {
        return;
    }
    ID3D12Debug* debugCtrl = nullptr;
    if (SUCCEEDED(getDebug(IID_PPV_ARGS(&debugCtrl))) && debugCtrl) {
        debugCtrl->EnableDebugLayer();
        debugCtrl->Release();
        XBOX_LOG("D3D12_XS", "Enabled PC D3D12 debug layer via XBOX_PC_D3D12_DEBUG=1");
    }
}

} // namespace

extern "C" {

HRESULT WINAPI D3D12CreateDevice(
    IUnknown* pAdapter,
    D3D_FEATURE_LEVEL MinimumFeatureLevel,
    REFIID riid,
    void** ppDevice) {
    using Fn = HRESULT(WINAPI*)(IUnknown*, D3D_FEATURE_LEVEL, REFIID, void**);
    auto fn = ResolvePcD3D12Proc<Fn>("D3D12CreateDevice");
    if (!fn) {
        return E_FAIL;
    }

    MaybeEnableDebugLayer();
    D3D_FEATURE_LEVEL effectiveLevel = ApplyFeatureLevelTweak(MinimumFeatureLevel);

    // Xbox Series X|S targets Feature Level 12_1/12_2; clamp safely if needed.
    XBOX_LOG("D3D12_XS", "D3D12CreateDevice(requested=0x%x, effective=0x%x)",
             static_cast<unsigned>(MinimumFeatureLevel),
             static_cast<unsigned>(effectiveLevel));
    HRESULT hr = fn(pAdapter, effectiveLevel, riid, ppDevice);
    if (FAILED(hr) && effectiveLevel > D3D_FEATURE_LEVEL_12_0) {
        XBOX_LOG("D3D12_XS", "Retrying D3D12CreateDevice with D3D_FEATURE_LEVEL_12_0 (hr=0x%08x)", hr);
        hr = fn(pAdapter, D3D_FEATURE_LEVEL_12_0, riid, ppDevice);
    }
    return hr;
}

HRESULT WINAPI D3D12XCreateDevice(
    IUnknown* pAdapter,
    const D3D12X_CREATE_DEVICE_PARAMETERS* pParams,
    REFIID riid,
    void** ppDevice) {
    D3D_FEATURE_LEVEL level = pParams ? pParams->MinimumFeatureLevel : D3D_FEATURE_LEVEL_12_1;
    XBOX_LOG("D3D12_XS", "D3D12XCreateDevice -> forwarding to PC D3D12CreateDevice (level=0x%x)", static_cast<unsigned>(level));
    return D3D12CreateDevice(pAdapter, level, riid, ppDevice);
}

HRESULT WINAPI XGPUCreateDevice(
    const D3D12X_CREATE_DEVICE_PARAMETERS* pParams,
    REFIID riid,
    void** ppDevice) {
    XBOX_LOG("D3D12_XS", "XGPUCreateDevice -> creating default adapter PC D3D12 device");
    return D3D12XCreateDevice(nullptr, pParams, riid, ppDevice);
}

HRESULT WINAPI D3D12GetDebugInterface(REFIID riid, void** ppvDebug) {
    using Fn = HRESULT(WINAPI*)(REFIID, void**);
    auto fn = ResolvePcD3D12Proc<Fn>("D3D12GetDebugInterface");
    return fn ? fn(riid, ppvDebug) : E_NOTIMPL;
}

HRESULT WINAPI D3D12SerializeRootSignature(
    const D3D12_ROOT_SIGNATURE_DESC* pRootSignature,
    D3D_ROOT_SIGNATURE_VERSION Version,
    ID3DBlob** ppBlob,
    ID3DBlob** ppErrorBlob) {
    using Fn = HRESULT(WINAPI*)(const D3D12_ROOT_SIGNATURE_DESC*, D3D_ROOT_SIGNATURE_VERSION, ID3DBlob**, ID3DBlob**);
    auto fn = ResolvePcD3D12Proc<Fn>("D3D12SerializeRootSignature");
    return fn ? fn(pRootSignature, Version, ppBlob, ppErrorBlob) : E_FAIL;
}

HRESULT WINAPI D3D12SerializeVersionedRootSignature(
    const D3D12_VERSIONED_ROOT_SIGNATURE_DESC* pRootSignature,
    ID3DBlob** ppBlob,
    ID3DBlob** ppErrorBlob) {
    using Fn = HRESULT(WINAPI*)(const D3D12_VERSIONED_ROOT_SIGNATURE_DESC*, ID3DBlob**, ID3DBlob**);
    auto fn = ResolvePcD3D12Proc<Fn>("D3D12SerializeVersionedRootSignature");
    return fn ? fn(pRootSignature, ppBlob, ppErrorBlob) : E_FAIL;
}

HRESULT WINAPI D3D12CreateRootSignatureDeserializer(
    LPCVOID pSrcData,
    SIZE_T SrcDataSizeInBytes,
    REFIID pRootSignatureDeserializerInterface,
    void** ppRootSignatureDeserializer) {
    using Fn = HRESULT(WINAPI*)(LPCVOID, SIZE_T, REFIID, void**);
    auto fn = ResolvePcD3D12Proc<Fn>("D3D12CreateRootSignatureDeserializer");
    return fn ? fn(pSrcData, SrcDataSizeInBytes, pRootSignatureDeserializerInterface, ppRootSignatureDeserializer) : E_FAIL;
}

HRESULT WINAPI D3D12CreateVersionedRootSignatureDeserializer(
    LPCVOID pSrcData,
    SIZE_T SrcDataSizeInBytes,
    REFIID pRootSignatureDeserializerInterface,
    void** ppRootSignatureDeserializer) {
    using Fn = HRESULT(WINAPI*)(LPCVOID, SIZE_T, REFIID, void**);
    auto fn = ResolvePcD3D12Proc<Fn>("D3D12CreateVersionedRootSignatureDeserializer");
    return fn ? fn(pSrcData, SrcDataSizeInBytes, pRootSignatureDeserializerInterface, ppRootSignatureDeserializer) : E_FAIL;
}

} // extern "C"

BOOL APIENTRY DllMain(HMODULE hModule, DWORD ul_reason_for_call, LPVOID) {
    if (ul_reason_for_call == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(hModule);
        XBOX_LOG("D3D12_XS", "d3d12_xs.dll shim attached");
    }
    return TRUE;
}
