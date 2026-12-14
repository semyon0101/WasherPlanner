#pragma once
#include <stdint.h>
#include <stddef.h>
#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error Little-endian target required
#endif
namespace lab {
constexpr uint8_t capacity = 24;
struct __attribute__((packed)) Sample { uint16_t dt; int16_t x, y, z; };
struct __attribute__((packed)) Frame {
    char magic[2];
    uint8_t version, count, scale, dlpf;
    uint16_t size;
    uint64_t sensor, boot;
    uint32_t seq;
    uint64_t index, us;
    uint32_t missed, errors, dropped;
    Sample samples[capacity];
};
constexpr size_t header = offsetof(Frame, samples);
static_assert(header == 56 && sizeof(Sample) == 8 && sizeof(Frame) == 248, "wire layout");
static_assert(offsetof(Frame, seq)==24 && offsetof(Frame, us)==36, "wire offsets");
inline bool valid(const Frame& f, size_t size) {
    if (size < header || f.magic[0]!='W' || f.magic[1]!='L' || f.version!=2 ||
        f.count==0 || f.count>capacity || f.scale>3 || f.dlpf!=3 ||
        size!=header+sizeof(Sample)*f.count || size!=f.size || f.samples[0].dt!=0) return false;
    for (unsigned i=1; i<f.count; ++i) if (!f.samples[i].dt) return false;
    return true;
}
}
