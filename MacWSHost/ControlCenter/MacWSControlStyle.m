#import "MacWSControlStyle.h"

UILabel *MacWSControlLabel(NSString *text, UIFont *font, UIColor *color) {
    UILabel *label = [UILabel new];
    label.text = text;
    label.font = font;
    label.textColor = color;
    label.numberOfLines = 0;
    return label;
}

UIButton *MacWSControlButton(id target, SEL action, NSString *symbol, BOOL prominent) {
    UIButton *button = [UIButton buttonWithType:UIButtonTypeSystem];
    UIButtonConfiguration *configuration = prominent
        ? [UIButtonConfiguration filledButtonConfiguration]
        : [UIButtonConfiguration grayButtonConfiguration];
    // Neutral, adaptive surfaces retain contrast over dark games and bright
    // documents. Reserve the accent for the primary action and selection.
    configuration.baseForegroundColor = prominent ? UIColor.whiteColor
                                                   : UIColor.labelColor;
    configuration.baseBackgroundColor = prominent ? UIColor.systemBlueColor
                                                   : UIColor.secondarySystemFillColor;
    configuration.image = [UIImage systemImageNamed:symbol];
    configuration.imagePadding = 8;
    configuration.cornerStyle = UIButtonConfigurationCornerStyleMedium;
    button.configuration = configuration;
    [button addTarget:target action:action forControlEvents:UIControlEventTouchUpInside];
    return button;
}

void MacWSSetButton(UIButton *button, NSString *title, NSString *symbol) {
    UIButtonConfiguration *configuration = [button.configuration copy];
    configuration.title = title;
    configuration.image = [UIImage systemImageNamed:symbol];
    button.configuration = configuration;
}

UILabel *MacWSSectionTitle(void) {
    UILabel *label = MacWSControlLabel(@"",
        [UIFont systemFontOfSize:11 weight:UIFontWeightBold],
        UIColor.secondaryLabelColor);
    label.accessibilityTraits = UIAccessibilityTraitHeader;
    return label;
}

UIStackView *MacWSControlPair(UIButton *left, UIButton *right) {
    UIStackView *pair = [[UIStackView alloc] initWithArrangedSubviews:@[left, right]];
    pair.distribution = UIStackViewDistributionFillEqually;
    pair.spacing = 8;
    return pair;
}

void MacWSFormatShortcut(UIButton *button) {
    UIButtonConfiguration *style = [button.configuration copy];
    style.baseBackgroundColor = UIColor.secondarySystemGroupedBackgroundColor;
    style.contentInsets = NSDirectionalEdgeInsetsMake(10, 12, 10, 8);
    style.preferredSymbolConfigurationForImage =
        [UIImageSymbolConfiguration configurationWithPointSize:16 weight:UIImageSymbolWeightMedium];
    style.imageColorTransformer = ^UIColor *(UIColor *color) {
        return [UIColor.systemBlueColor colorWithAlphaComponent:CGColorGetAlpha(color.CGColor)];
    };
    style.titleLineBreakMode = NSLineBreakByTruncatingTail;
    button.configuration = style;
    button.contentHorizontalAlignment = UIControlContentHorizontalAlignmentLeading;
    button.titleLabel.adjustsFontSizeToFitWidth = YES;
    button.titleLabel.minimumScaleFactor = 0.75;
    NSLayoutConstraint *height = [button.heightAnchor constraintGreaterThanOrEqualToConstant:46];
    height.priority = UILayoutPriorityRequired - 1; // Optional shortcuts collapse when unavailable.
    height.active = YES;
}

UITextField *MacWSAppSearchField(id<UITextFieldDelegate> delegate) {
    UITextField *field = [UITextField new];
    field.delegate = delegate;
    field.returnKeyType = UIReturnKeyGo;
    field.clearButtonMode = UITextFieldViewModeWhileEditing;
    field.autocorrectionType = UITextAutocorrectionTypeNo;
    field.autocapitalizationType = UITextAutocapitalizationTypeNone;
    field.backgroundColor = [UIColor.secondarySystemFillColor
        colorWithAlphaComponent:0.52];
    field.layer.cornerRadius = 11;
    [field.heightAnchor constraintEqualToConstant:44].active = YES;
    UIImageView *icon = [[UIImageView alloc] initWithImage:[UIImage systemImageNamed:@"magnifyingglass"]];
    icon.contentMode = UIViewContentModeCenter;
    icon.tintColor = UIColor.secondaryLabelColor;
    icon.frame = CGRectMake(0, 0, 38, 44);
    field.leftView = icon;
    field.leftViewMode = UITextFieldViewModeAlways;
    field.font = [UIFont preferredFontForTextStyle:UIFontTextStyleSubheadline];
    field.layer.cornerCurve = kCACornerCurveContinuous;
    return field;
}

UIStackView *MacWSControlColumn(NSArray<UIView *> *views, CGFloat gap) {
    UIStackView *stack = [[UIStackView alloc] initWithArrangedSubviews:views];
    stack.axis = UILayoutConstraintAxisVertical;
    stack.spacing = gap;
    return stack;
}

UIVisualEffectView *MacWSControlToggle(UIButton *button) {
    UIVisualEffectView *toggle = [[UIVisualEffectView alloc] initWithEffect:
        [UIBlurEffect effectWithStyle:UIBlurEffectStyleSystemChromeMaterial]];
    toggle.translatesAutoresizingMaskIntoConstraints = NO;
    toggle.layer.cornerRadius = 7;
    toggle.layer.cornerCurve = kCACornerCurveContinuous;
    toggle.layer.borderWidth = 0.5;
    toggle.layer.borderColor =
        [UIColor.separatorColor colorWithAlphaComponent:0.28].CGColor;
    toggle.clipsToBounds = YES;
    button.translatesAutoresizingMaskIntoConstraints = NO;
    UIButtonConfiguration *configuration =
        [UIButtonConfiguration plainButtonConfiguration];
    configuration.image = [UIImage systemImageNamed:@"switch.2"];
    configuration.preferredSymbolConfigurationForImage =
        [UIImageSymbolConfiguration configurationWithPointSize:14
            weight:UIImageSymbolWeightMedium];
    configuration.baseForegroundColor = UIColor.labelColor;
    configuration.contentInsets = NSDirectionalEdgeInsetsMake(2, 6, 2, 6);
    button.configuration = configuration;
    [toggle.contentView addSubview:button];
    [NSLayoutConstraint activateConstraints:@[
        [button.leadingAnchor constraintEqualToAnchor:
            toggle.contentView.leadingAnchor],
        [button.trailingAnchor constraintEqualToAnchor:
            toggle.contentView.trailingAnchor],
        [button.topAnchor constraintEqualToAnchor:
            toggle.contentView.topAnchor],
        [button.bottomAnchor constraintEqualToAnchor:
            toggle.contentView.bottomAnchor],
    ]];
    return toggle;
}
