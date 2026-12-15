#pragma once
#import <Foundation/Foundation.h>
#import "MacWSControlState.h"

@class MacWSControlClient;

NS_ASSUME_NONNULL_BEGIN

// One workspace is shared by all Host Scenes. Only a confirmed user action
// starts a check. Notifications update the panels without any polling.
extern NSNotificationName const MacWSSessionCheckDidChange;

@interface MacWSSessionCheck : NSObject
+ (BOOL)isRunning;
+ (BOOL)canStartInState:(MacWSControlState)state;
+ (void)startWithClient:(MacWSControlClient *)client network:(BOOL)network
            stillActive:(BOOL (^)(void))stillActive;
+ (nullable NSString *)summaryForEnglish:(BOOL)english;
@end

NS_ASSUME_NONNULL_END
