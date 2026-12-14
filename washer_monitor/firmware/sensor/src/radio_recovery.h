#pragma once
#include <stdint.h>

struct RadioRecovery {
    unsigned failures;
    uint32_t lastScan;
    constexpr RadioRecovery completed(bool success) const {
        return {success ? 0u : (failures < 8 ? failures + 1 : 8), lastScan};
    }
    constexpr RadioRecovery scanned(uint32_t now) const { return {0, now}; }
    constexpr bool cooldownElapsed(uint32_t now) const { return now - lastScan >= 15000u; }
    constexpr bool shouldScan(uint32_t now) const { return failures >= 8 && cooldownElapsed(now); }
};

constexpr bool callbackExpired(uint32_t now, uint32_t started) {
    return now - started >= 2000u;
}

// On recovery visit distinct advertised channels in ascending order, wrapping at the end.
constexpr int recoveryChannel(int previous, int strongest, int lowest, int nextHigher) {
    return previous == 0 ? strongest : (nextHigher ? nextHigher : lowest);
}
