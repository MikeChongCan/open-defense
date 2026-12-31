#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

bool od_installed(const uint8_t *, size_t, const uint8_t *, size_t);
bool od_reserve_update(const char *);
void od_cancel_update(void);

typedef int32_t ODUpdateStep(bool);
typedef ODUpdateStep *ODStartUpdates(bool (*reserve)(const char *), void (*cancel)(void));
