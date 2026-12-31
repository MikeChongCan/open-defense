#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

pid_t od_installer_pid(void);
int32_t od_enter(const uint8_t *dir, size_t len);
void od_leave(int32_t fd);
bool od_handoff(int state, int installation);
void od_finish_handoff(void);
bool od_configure(const uint8_t *dir, size_t len);
bool od_update_busy(void);
int32_t od_reserve_update(void);
int32_t od_stage_update(void);
void od_cancel_update(void);

bool od_update_init(const uint8_t *dir, size_t len, bool menu);
int32_t od_update_step(void);

typedef int32_t ODUpdateStep(void);
typedef ODUpdateStep *ODStartUpdates(int32_t (*stage)(void), pid_t (*installer)(void), void (*cancel)(void));
