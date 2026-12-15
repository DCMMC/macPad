#pragma once
#import <UIKit/UIKit.h>
#import "MacWSControlState.h"

// UIControl and the search field delegate hold non-owning references. All
// workspace operations, confirmations and responder changes stay on the Scene.
@protocol MacWSControlCenterActions <UITextFieldDelegate>
- (void)hideControls;
- (void)showControls;
- (void)primaryAction;
- (void)retryStartupAction;
- (void)repairDesktopAction;
- (void)checkSessionAction;
- (void)showInstalledApps;
- (void)chooseAppInstaller;
- (void)chooseDocument;
- (void)launchApplication:(UIButton *)sender;
- (void)confirmCS2OnlineLaunch;
- (void)openWindowPicker;
- (void)closeCurrentWindow;
- (void)openFullscreenWorkspace;
- (void)keyboardAction;
- (void)resetZoomAction;
- (void)inputModeChanged:(UISegmentedControl *)sender;
- (void)densityChanged:(UISegmentedControl *)sender;
- (void)zoomScaleChanged:(UISegmentedControl *)sender;
- (void)languageChanged:(UISegmentedControl *)sender;
@end

@interface MacWSControlCenter : UIVisualEffectView
- (instancetype)initWithTarget:(id<MacWSControlCenterActions>)target;
- (void)installInView:(UIView *)view topAnchor:(NSLayoutYAxisAnchor *)top;

// The toggle is a sibling above the workspace and remains visible when the
// panel is hidden. The Scene coordinates this pair with the keyboard overlay.
@property(nonatomic, readonly) UIVisualEffectView *toggle;
@property(nonatomic, readonly) UITextField *appSearchField;
@property(nonatomic, readonly) UIButton *windowPickerButton;
@property(nonatomic, readonly) UISegmentedControl *inputModeControl;
@property(nonatomic, readonly) UISegmentedControl *densityControl;
@property(nonatomic, readonly) UISegmentedControl *zoomScaleControl;
@property(nonatomic, readonly) UILabel *inputLabel;

- (void)setEnglish:(BOOL)english;
- (void)setControlsEnabled:(BOOL)enabled;
- (void)setNotice:(NSString *)notice success:(BOOL)success;
- (void)setFullscreen:(BOOL)fullscreen hasWindow:(BOOL)hasWindow;
- (void)setKeyboardActive:(BOOL)active;
- (void)setWindowCount:(NSUInteger)count;
- (void)setDisplayStatus:(NSString *)status;
- (void)setInteropStatus:(NSString *)status connected:(BOOL)connected;
- (void)applyState:(MacWSControlState)state reply:(NSDictionary *)reply;
- (void)showStartupRequest;
- (BOOL)hideVisibleLog;
- (void)showLog:(NSString *)text;
@end
