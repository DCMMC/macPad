#pragma once
#include <spawn.h>
#include <stdbool.h>

// Calls made inside libmachook are not dyld-interposed. The Steam workspace
// and process adapters enter the same translation decision explicitly.
int MacWSSpawnWorkspaceExecutable(pid_t *pid, const char *file,
        const posix_spawn_file_actions_t *actions, const posix_spawnattr_t *attributes,
        char *const argv[], char *const envp[], bool searchPath);
