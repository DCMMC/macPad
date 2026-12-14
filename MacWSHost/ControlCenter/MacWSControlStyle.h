#pragma once
#import <UIKit/UIKit.h>

UIButton *MacWSControlButton(id target, SEL action, NSString *symbol, BOOL prominent);
void MacWSSetButton(UIButton *button, NSString *title, NSString *symbol);
UILabel *MacWSControlLabel(NSString *text, UIFont *font, UIColor *color);
UILabel *MacWSSectionTitle(void);
UIStackView *MacWSControlColumn(NSArray<UIView *> *views, CGFloat gap);
UIStackView *MacWSControlPair(UIButton *left, UIButton *right);
void MacWSFormatShortcut(UIButton *button);
UITextField *MacWSAppSearchField(id<UITextFieldDelegate> delegate);
UIVisualEffectView *MacWSControlToggle(UIButton *button);
