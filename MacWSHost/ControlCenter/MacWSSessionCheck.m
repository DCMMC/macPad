#import "MacWSSessionCheck.h"
#import "MacWSControlClient.h"
#import "macws_control_protocol.h"

NSNotificationName const MacWSSessionCheckDidChange = @"MacWSSessionCheckDidChange";

// Main queue only. Never store the raw response, which may instead contain
// an unrelated service error. A completed check can have failing items.
static NSObject *active;
static NSArray<NSString *> *outcomes;
static NSString *issue;

static NSArray<NSString *> *ParseOutcomes(NSString *message, BOOL network) {
    NSArray *keys = @[@"login", @"local", @"network", @"web"];
    NSArray<NSString *> *lines = [message componentsSeparatedByString:@"\n"];
    if (lines.count != (network ? 4u : 2u)) return nil;
    NSMutableArray *result = [NSMutableArray array];
    for (NSUInteger i = 0; i < lines.count; ++i) {
        NSArray<NSString *> *fields = [lines[i] componentsSeparatedByString:@"="];
        if (fields.count != 2 || ![fields.firstObject isEqual:keys[i]]) return nil;
        NSString *value = fields.lastObject;
        BOOL terminated = (i == 1 || i == 3) && [value isEqual:@"terminated"];
        if (!terminated && ![@[@"pass", @"fail", @"timeout"] containsObject:value]) return nil;
        [result addObject:value];
    }
    return result;
}

static void NotifyPanels(void) {
    [NSNotificationCenter.defaultCenter postNotificationName:MacWSSessionCheckDidChange object:nil];
}

static void Finish(NSObject *request, NSString *error) {
    if (active != request) return;
    active = nil;
    issue = error;
    NotifyPanels();
}

@implementation MacWSSessionCheck
+ (BOOL)isRunning { return active != nil; }

+ (BOOL)canStartInState:(MacWSControlState)state {
    return !active && state.running && MacWSCanLaunchApp(state) &&
        NSProcessInfo.processInfo.thermalState == NSProcessInfoThermalStateNominal;
}

+ (void)startWithClient:(MacWSControlClient *)client network:(BOOL)network
            stillActive:(BOOL (^)(void))stillActive {
    if (active || !stillActive()) return;
    NSObject *request = [NSObject new];
    active = request;
    outcomes = nil;
    issue = nil;
    if (NSProcessInfo.processInfo.thermalState != NSProcessInfoThermalStateNominal) {
        Finish(request, @"thermal");
        return;
    }
    NotifyPanels();
    // Hostd bounds the work. A lost XPC reply must not strand every Scene's
    // button. This single UI deadline never retries or cancels remote work.
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 90 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        Finish(request, @"unavailable");
    });
    [client fetchStatus:^(NSDictionary *status) {
        if (active != request) return;
        MacWSControlState state = MacWSControlStateFromReply(status);
        if (!stillActive() || !state.connected || !state.running || !state.rootReady) {
            Finish(request, @"unavailable");
            return;
        }
        if (state.busy) {
            Finish(request, @"busy");
            return;
        }
        if (NSProcessInfo.processInfo.thermalState != NSProcessInfoThermalStateNominal) {
            Finish(request, @"thermal");
            return;
        }
        [client performOperation:@MACWS_CONTROL_OP_CHECK_SESSION
            arguments:@{@MACWS_CONTROL_KEY_CHECK_MODE: network ? @"network" : @"local"}
            completion:^(NSDictionary *reply) {
                if (active != request) return;
                NSString *message = reply[@"message"];
                if (![message isKindOfClass:NSString.class] || message.length > 96 ||
                    [reply[@"connection_error"] boolValue]) {
                    Finish(request, @"unavailable");
                    return;
                }
                if ([reply[@"ok"] boolValue]) {
                    outcomes = ParseOutcomes(message, network);
                    Finish(request, outcomes ? nil : @"invalid");
                } else {
                    NSArray *known = @[@"unavailable", @"busy", @"thermal", @"sleeping", @"cooldown", @"invalid"];
                    Finish(request, [known containsObject:message] ? message : @"unknown");
                }
            }];
    }];
}

+ (NSString *)summaryForEnglish:(BOOL)english {
    if (active) return english ? @"Checking macOS… This may take a minute."
                              : @"正在检查 macOS，可能需要一分钟。";
    if (issue) {
        NSDictionary *messages = @{
            @"thermal": english ? @"Let the iPad cool down first." : @"请等待 iPad 降温后再试。",
            @"busy": english ? @"The workspace is busy." : @"工作区正忙，请稍后再试。",
            @"sleeping": english ? @"Wake the workspace first." : @"请先唤醒工作区。",
            @"cooldown": english ? @"Wait before checking again." : @"请稍候再检查。",
            @"invalid": english ? @"Unexpected check format." : @"自检请求或结果格式异常。",
            @"unavailable": english ? @"Check unavailable. Verify the workspace is running."
                                    : @"暂时无法自检，请确认工作区正在运行。",
        };
        return messages[issue] ?: (english ? @"Couldn’t complete the check." : @"未能完成自检。");
    }
    if (!outcomes) return nil;
    NSArray *names = english ? @[@"User session", @"Local page", @"HTTPS", @"Web page"]
                             : @[@"用户会话", @"本地网页", @"HTTPS 连接", @"在线网页"];
    NSDictionary *labels = @{
        @"pass": english ? @"Passed" : @"通过", @"fail": english ? @"Failed" : @"未通过",
        @"timeout": english ? @"Timed out" : @"超时",
        @"terminated": english ? @"Web process exited" : @"网页进程已退出",
    };
    NSMutableArray *lines = [NSMutableArray array];
    for (NSUInteger i = 0; i < outcomes.count; ++i)
        [lines addObject:[NSString stringWithFormat:@"%@ · %@", names[i], labels[outcomes[i]]]];
    return [lines componentsJoinedByString:@"\n"];
}
@end
