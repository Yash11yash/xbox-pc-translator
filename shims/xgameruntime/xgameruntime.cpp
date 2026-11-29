// Xbox GDK Runtime Shim (Starter Implementation)
//
// Provides minimal Win32-backed or stubbed implementations for common GDK
// initialization, system query, task queue, user, and save-game APIs.

#include "logger.hpp"

#include <cstdint>

namespace {

enum class XSystemDeviceType : uint32_t {
    Unknown = 0,
    Pc = 1,
    XboxOne = 2,
    XboxOneS = 3,
    XboxOneX = 4,
    XboxScarlettLockhart = 5, // Xbox Series S
    XboxScarlettAnaconda = 6, // Xbox Series X
};

struct FakeTaskQueue {
    uint32_t magic = 0x58545131; // 'XTQ1'
};

} // namespace

extern "C" {

HRESULT WINAPI XGameRuntimeInitialize() {
    XBOX_LOG("XGAMERUNTIME", "XGameRuntimeInitialize() -> S_OK");
    return S_OK;
}

void WINAPI XGameRuntimeUninitialize() {
    XBOX_LOG("XGAMERUNTIME", "XGameRuntimeUninitialize()");
}

XSystemDeviceType WINAPI XSystemGetDeviceType() {
    char mode[64] = {};
    if (GetEnvironmentVariableA("XBOX_PC_DEVICE_MODE", mode, sizeof(mode)) > 0) {
        if (_stricmp(mode, "XboxScarlettAnaconda") == 0) {
            XBOX_LOG("XGAMERUNTIME", "XSystemGetDeviceType() -> XboxScarlettAnaconda");
            return XSystemDeviceType::XboxScarlettAnaconda;
        }
        if (_stricmp(mode, "XboxScarlettLockhart") == 0) {
            XBOX_LOG("XGAMERUNTIME", "XSystemGetDeviceType() -> XboxScarlettLockhart");
            return XSystemDeviceType::XboxScarlettLockhart;
        }
    }
    XBOX_LOG("XGAMERUNTIME", "XSystemGetDeviceType() -> Pc");
    return XSystemDeviceType::Pc;
}

HRESULT WINAPI XTaskQueueCreate(
    uint32_t workMode,
    uint32_t completionMode,
    void** queue) {
    XBOX_LOG("XGAMERUNTIME", "XTaskQueueCreate(work=%u, completion=%u)", workMode, completionMode);
    if (!queue) {
        return E_INVALIDARG;
    }
    *queue = new FakeTaskQueue();
    return S_OK;
}

void WINAPI XTaskQueueCloseHandle(void* queue) {
    XBOX_LOG("XGAMERUNTIME", "XTaskQueueCloseHandle(%p)", queue);
    delete static_cast<FakeTaskQueue*>(queue);
}

HRESULT WINAPI XUserGetMaxUsers(uint32_t* maxUsers) {
    if (!maxUsers) {
        return E_INVALIDARG;
    }
    *maxUsers = 1;
    XBOX_LOG("XGAMERUNTIME", "XUserGetMaxUsers() -> 1");
    return S_OK;
}

HRESULT WINAPI XGameSaveInitializeProvider(
    void* /*user*/,
    const char* scid,
    bool syncOnDemand,
    void** provider) {
    XBOX_LOG("XGAMERUNTIME", "XGameSaveInitializeProvider(scid=%s, sync=%d) -> stubbed", scid ? scid : "(null)", syncOnDemand ? 1 : 0);
    if (!provider) {
        return E_INVALIDARG;
    }
    *provider = reinterpret_cast<void*>(0x1);
    return S_OK;
}

} // extern "C"

BOOL APIENTRY DllMain(HMODULE hModule, DWORD ul_reason_for_call, LPVOID) {
    if (ul_reason_for_call == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(hModule);
        XBOX_LOG("XGAMERUNTIME", "xgameruntime.dll shim attached");
    }
    return TRUE;
}
