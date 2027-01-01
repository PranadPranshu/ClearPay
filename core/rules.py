from core.schemas import RuleOutcome, RuleResult, RuleSeverity


def check(
    rule_id: str,
    title: str,
    expected: str,
    observed: str | None,
    *,
    passed: bool,
    success: str,
    failure: str,
    action: str,
    severity: RuleSeverity = RuleSeverity.REVIEW,
) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        title=title,
        expected_value=expected,
        observed_value=observed,
        outcome=RuleOutcome.PASS if passed else RuleOutcome.FAIL,
        severity=RuleSeverity.INFO if passed else severity,
        explanation=success if passed else failure,
        recommended_action=None if passed else action,
    )


def skipped(rule_id: str, title: str, expected: str, explanation: str) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        title=title,
        expected_value=expected,
        outcome=RuleOutcome.SKIPPED,
        severity=RuleSeverity.INFO,
        explanation=explanation,
    )
