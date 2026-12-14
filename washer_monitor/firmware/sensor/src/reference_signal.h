#pragma once
#include <math.h>
#include "../../shared/protocol.h"

namespace reference {
struct Stage { unsigned hz; double amplitudeG; };
constexpr Stage stages[] = {{0,0}, {1,.02}, {2,.05}, {20,.2}, {25,.4}};

// Maximum magnitude is 0.4 * 16384 counts on X and 16384 counts on Z.
constexpr int16_t counts(double value) {
    return static_cast<int16_t>(value < 0 ? value - .5 : value + .5);
}
constexpr lab::Sample sample(Stage stage, unsigned tick, int lsbPerG) {
    return {0, counts(lsbPerG * stage.amplitudeG * sin(2*M_PI*stage.hz*tick/100)),
            0, static_cast<int16_t>(lsbPerG)};
}
}

constexpr lab::Sample referenceSample(uint64_t slot, unsigned scale) {
    return reference::sample(reference::stages[(slot/3000)%5], slot%100, 16384 >> scale);
}
