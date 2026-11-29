#pragma once

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <cstdarg>
#include <cstdio>
#include <mutex>
#include <string>

namespace xbox_pc {

/// Thread-safe trace logger used by all Xbox-to-PC shim DLLs.
class TraceLogger {
public:
    static TraceLogger& Instance() {
        static TraceLogger instance;
        return instance;
    }

    void Log(const char* component, const char* fmt, ...) {
        std::lock_guard<std::mutex> lock(mutex_);
        EnsureOpened();
        if (disabled_) {
            return;
        }

        char msg[2048];
        va_list args;
        va_start(args, fmt);
        std::vsnprintf(msg, sizeof(msg), fmt, args);
        va_end(args);

        char line[2304];
        std::snprintf(line, sizeof(line), "[%s] %s\n", component, msg);

        OutputDebugStringA(line);
        if (file_ != nullptr) {
            std::fputs(line, file_);
            std::fflush(file_);
        }
    }

    ~TraceLogger() {
        if (file_ != nullptr) {
            std::fclose(file_);
            file_ = nullptr;
        }
    }

private:
    TraceLogger() = default;

    void EnsureOpened() {
        if (opened_) {
            return;
        }
        opened_ = true;

        char lvl[32] = {};
        if (GetEnvironmentVariableA("XBOX_PC_LOG_LEVEL", lvl, sizeof(lvl)) > 0 &&
            _stricmp(lvl, "Off") == 0) {
            disabled_ = true;
            return;
        }

        char env_path[MAX_PATH] = {};
        DWORD len = GetEnvironmentVariableA("XBOX_PC_LOG_PATH", env_path, MAX_PATH);
        const char* path = (len > 0 && len < MAX_PATH) ? env_path : "xbox_pc_trace.log";
        fopen_s(&file_, path, "a");
    }

    std::mutex mutex_;
    FILE* file_ = nullptr;
    bool opened_ = false;
    bool disabled_ = false;
};

} // namespace xbox_pc

#define XBOX_LOG(component, fmt, ...) \
    ::xbox_pc::TraceLogger::Instance().Log(component, fmt, ##__VA_ARGS__)
