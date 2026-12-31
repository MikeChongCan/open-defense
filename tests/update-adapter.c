// The real loader must still load the adapter during an update. The test
// adapter calls the production staging callback when the test requests it.
#include "../source/packages/updates/bridge.h"

ODStartUpdates od_start_updates;
ODUpdateStep *od_start_updates(int32_t (*stage)(void), pid_t (*installer)(void), void (*cancel)(void))
{
    return installer && cancel ? stage : NULL;
}
