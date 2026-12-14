#pragma once
#import <Foundation/Foundation.h>

typedef NS_ENUM(NSUInteger, MacWSRetirementReason) {
    MacWSRetireWindowless,
    MacWSRetireCatalogRefresh,
};

// For the existing bounded recovery transactions only. Never use to close
// user documents on workspace shutdown. A service can verify an alternative
// executable spelling only through its own current job identity.
typedef BOOL (^MacWSJobMatches)(pid_t pid, NSString *actualPath);
BOOL MacWSRetireApplication(pid_t pid, NSString *path, MacWSRetirementReason reason,
                            MacWSJobMatches jobMatches, NSString **message);
