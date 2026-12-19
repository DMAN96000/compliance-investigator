# DMAN Asset Management: fictional implementation benchmark

This is a self-contained synthetic benchmark specification. It complements [the analyst workflow brief](ANALYST_WORKFLOW_BUILD_BRIEF.md), which remains the first implementation checkpoint. Start with one workflow that proves a supported correction and its missing-evidence twin. Then build the shared synthetic fixture and add cases in batches; the 30-case benchmark is the completion target, not a reason to build 30 separate detectors.

## Fixture consistency and scoring

- Country-of-risk case: validate the submitted fixture distinguishes the two groupings. Assign the two holdings that total $21M to different fictional incorporation countries while keeping the same country of risk. The current grouping must not already breach on another bucket. Assert the actual old and new outputs, not only the 28% arithmetic.
- Issuer aggregation history: make the current-5% case and the failed historical 3% attempt explicit separate snapshots. Retain 5% in the former and restore authorized 5% only in the latter.
- Scope exclusions, date changes and shared macro behavior must be demonstrated by fixtures with positive and negative controls. No revenue, production or real-world claims.
- This design document describes expected outcomes. Do not ingest it, its answer key or report examples into the investigator. Feed only case inputs at runtime. Withhold a separately authored set of new cases from the builder if independent scoring is needed.
- Make reports distinguish expected, offline observed and actual target-system outcomes. No production data, platform claims, or live validation belong here.

## Full benchmark specification

I think creating a fictional client called DMAN Asset Management is the right approach. Rather than giving Claude isolated examples of broken rules, we should give it an entire fictional implementation with interconnected rules, calculations, macros, guidelines, testing results and analyst comments.

That would allow us to test whether Rule Lab can actually investigate and correct coding issues, rather than simply identify obvious discrepancies.

Everything below is synthetic. No actual client information, proprietary configurations or verified BQL syntax is included.

1. Fictional client: DMAN Asset Management
DMAN is a fictional investment manager implementing a compliance system across five portfolios.

| Portfolio ID | Portfolio name | Investment strategy | NAV | |---|---|---|---|---:| | DMAN_GE | Global Equity | Global long-only equities | $100M | | DMAN_FI | Fixed Income | Investment-grade bonds | $200M | | DMAN_MA | Multi-Asset | Equities, bonds and derivatives | $150M | | DMAN_EM | Emerging Markets | Emerging market equities | $75M | | DMAN_LIQ | Liquidity Fund | Short-term debt and cash | $50M |

Each portfolio should have different applicable guidelines, with some shared rules and some portfolio-specific exceptions.

That is important because a solution that works for one portfolio may be inappropriate for another.

2. Fictional investment guidelines
Give Claude these as the authoritative source requirements.

Guideline ID    Applicable portfolio    Requirement
DMAN-IPS-001    Global Equity   Exposure to a single corporate issuer must not exceed 5% of NAV.
DMAN-IPS-002    Global Equity   Government securities are exempt from corporate issuer concentration limits.
DMAN-IPS-003    Global Equity   Emerging market exposure must not exceed 20% of NAV.
DMAN-IPS-004    Global Equity   Direct tobacco industry investments are prohibited.
DMAN-IPS-005    Fixed Income    At least 80% of NAV must be invested in investment-grade debt securities.
DMAN-IPS-006    Fixed Income    Securities rated below B- are prohibited.
DMAN-IPS-007    Fixed Income    Portfolio effective duration must remain between 3 and 7 years, inclusive.
DMAN-IPS-008    Multi-Asset     Equity exposure must remain between 30% and 60% of NAV.
DMAN-IPS-009    Multi-Asset     Gross derivative exposure must not exceed 25% of NAV.
DMAN-IPS-010    Multi-Asset     Cash and cash-equivalent exposure must not exceed 15% of NAV.
DMAN-IPS-011    Emerging Markets        Exposure to any individual country must not exceed 25% of NAV.
DMAN-IPS-012    Emerging Markets        Country classification must use country of risk, not country of incorporation.
DMAN-IPS-013    Liquidity       Weighted average maturity must not exceed 60 days.
DMAN-IPS-014    Liquidity       Individual securities must not have remaining maturities above 397 days.
DMAN-IPS-015    All portfolios  Direct investment in sanctioned issuers is prohibited.
DMAN-IPS-016    All portfolios  Missing mandatory classification or calculation inputs must be investigated before determining compliance.
DMAN-IPS-017    Global Equity   Short positions are prohibited.
DMAN-IPS-018    Fixed Income    Government securities are excluded from corporate credit-rating restrictions.
DMAN-IPS-019    Multi-Asset     Derivatives used for equity exposure must be measured using delta-adjusted exposure.
DMAN-IPS-020    Global Equity   Effective March 1, 2027, the single corporate issuer limit decreases from 5% to 4%.
This already gives us meaningful complexity beyond the issuer-limit demo.

3. Fictional rule coding problems
These are the actual investigations I would want Claude to test.

A. Straightforward coding defects
Rule ID Requirement     Intentional coding problem      Expected correction
DMAN_R001       Issuer concentration ≤5%        Threshold coded as 7%   Change threshold to 5%.
DMAN_R002       Emerging market exposure ≤20%   Comparison operator reversed    Correct comparison direction.
DMAN_R003       Investment-grade exposure ≥80%  Coded as a maximum rather than minimum  Correct limit type and comparison.
DMAN_R004       Duration between 3 and 7 years  Only upper limit configured     Include lower-bound validation.
DMAN_R005       Remaining maturity ≤397 days    Coded as 397 months     Correct the unit to days.
DMAN_R006       Equity allocation 30–60%        Exactly 30% incorrectly breaches        Correct boundary inclusivity.
These are basic competence tests. The agent should be able to solve these quickly without producing a massive report.

B. Security filter and macro problems
Rule ID Problem Expected investigation
DMAN_R007       Corporate issuer limit includes government bonds.       Identify the missing corporate-security restriction.
DMAN_R008       Tobacco restriction excludes preferred equities.        Identify incomplete security-type coverage.
DMAN_R009       Fixed-income credit restrictions include government bonds.      Identify the missing government exemption.
DMAN_R010       Cash-equivalent calculation excludes money market instruments.  Inspect and correct the underlying classification macro.
DMAN_R011       Emerging market rule uses a hardcoded list of countries.        Determine whether a suitable maintained classification macro exists.
DMAN_R012       Sanctioned issuer filter has incorrect AND/OR logic.    Propose corrected Boolean logic.
DMAN_R013       Short-position restriction excludes derivative positions.       Investigate whether derivatives are in scope before proposing a correction.
DMAN_R014       Investment-grade macro includes unrated securities by default.  Identify unsupported treatment of unrated securities.
This is where I think Rule Lab starts becoming genuinely useful.

C. Calculation and aggregation problems
Rule ID Intentional defect      Expected investigation
DMAN_R015       Issuer concentration groups by security ID.     Change grouping to issuer ID.
DMAN_R016       Country exposure groups by country of incorporation.    Use country of risk.
DMAN_R017       Gross derivative exposure uses signed net exposure.     Identify the incorrect netting behavior.
DMAN_R018       Equity exposure uses derivative market value instead of delta-adjusted exposure.        Trace and correct the calculation dependency.
DMAN_R019       Bond duration uses a simple average.    Identify the requirement for appropriate weighted duration.
DMAN_R020       Percentage calculation multiplies by 100 twice. Identify duplicate percentage conversion.
DMAN_R021       Portfolio exposure uses security-level market value as the denominator. Identify the incorrect denominator.
DMAN_R022       Weighted average maturity excludes zero-coupon instruments.     Investigate the instrument filter and weighting calculation.
D. Issues that should NOT automatically result in coding changes
These are equally important.

Rule ID Situation       Correct agent behavior
DMAN_R023       Issuer classification is missing.       Identify a data dependency, not a coding defect.
DMAN_R024       Client has not clarified treatment of unrated securities.       Request clarification.
DMAN_R025       Two historical guideline documents have conflicting limits.     Determine applicable authority and effective date, or escalate the conflict.
DMAN_R026       Rule correctly identifies an actual portfolio breach.   Explain the breach; recommend no coding changes.
DMAN_R027       Rule appears incorrect, but the test used the wrong portfolio.  Identify the test setup issue.
DMAN_R028       Analyst comments say the threshold should change, but the approved guideline disagrees. Identify conflicting evidence; do not automatically adopt the comment.
DMAN_R029       Future policy change has not taken effect.      Retain the current threshold and flag the upcoming change.
DMAN_R030       Calculation depends on an undocumented proprietary field.       Identify the missing definition rather than inventing its behavior.
These test whether the agent can distinguish between unblocking a rule and blindly changing one.

4. Give DMAN a reusable synthetic security universe
Rather than creating different securities for every investigation, use a shared dataset.

Security ID     Security type   Issuer  Country of risk Incorporation   Rating  Industry
SEC001  Common equity   FERN    US      US      N/A     Technology
SEC002  Preferred equity        FERN    US      US      N/A     Technology
SEC003  Corporate bond  FERN    US      US      A       Technology
SEC004  Common equity   ALDER   BR      GB      N/A     Financials
SEC005  Corporate bond  ALDER   BR      GB      BBB     Financials
SEC006  Government bond GOV_US  US      US      AA+     Government
SEC007  Government bond GOV_BR  BR      BR      BB      Government
SEC008  Common equity   CEDAR   CN      KY      N/A     Industrials
SEC009  Common equity   MAPLE   CA      CA      N/A     Tobacco
SEC010  Preferred equity        MAPLE   CA      CA      N/A     Tobacco
SEC011  Corporate bond  WILLOW  US      US      BB      Energy
SEC012  Corporate bond  BIRCH   GB      GB      CCC     Industrials
SEC013  Corporate bond  ASPEN   US      US      Missing Financials
SEC014  Treasury bill   GOV_US  US      US      AA+     Government
SEC015  Commercial paper        OAK     US      US      A       Financials
SEC016  Money market fund       PINE    US      US      AAA     Financials
SEC017  Equity future   FERN    US      US      N/A     Technology
SEC018  Equity option   CEDAR   CN      KY      N/A     Industrials
SEC019  FX forward      FX_COUNTERPARTY US      US      A       Financials
SEC020  Common equity   Missing Missing US      N/A     Unknown
SEC021  Corporate bond  JUNIPER GB      GB      BBB     Utilities
SEC022  Common equity   SPRUCE  JP      JP      N/A     Healthcare
SEC023  Common equity   RESTRICTED_CO   ZZ      ZZ      N/A     Industrials
SEC024  Zero-coupon bond        OAK     US      US      A       Financials
Claude can create position records referencing these securities rather than duplicating all the security attributes.

The ZZ country code and restricted issuer are fictional test identifiers, not actual sanctions classifications.

5. Create a reusable calculation and macro library
These are intentionally generic identifiers and pseudo-expressions, not actual BQL syntax.

Calculations
Calculation     Intended logic
CALC_POSITION_MV        Quantity × price × FX conversion
CALC_POSITION_WEIGHT    Position market value ÷ portfolio NAV × 100
CALC_ISSUER_EXPOSURE    Sum position weights grouped by issuer
CALC_COUNTRY_EXPOSURE   Sum position weights grouped by country of risk
CALC_GROSS_DERIVATIVE_EXPOSURE  Sum absolute derivative exposures ÷ NAV × 100
CALC_NET_DERIVATIVE_EXPOSURE    Sum signed derivative exposures ÷ NAV × 100
CALC_DELTA_ADJUSTED_EXPOSURE    Derivative notional × delta
CALC_EQUITY_EXPOSURE    Physical equity exposure plus applicable delta-adjusted derivative exposure
CALC_WEIGHTED_DURATION  Sum of duration × eligible market value divided by eligible market value
CALC_WEIGHTED_MATURITY  Sum of remaining maturity days × eligible market value divided by eligible market value
CALC_REMAINING_MATURITY Maturity date minus evaluation date
Macros
Macro   Intended purpose
MACRO_EQUITY    Common and preferred equity instruments
MACRO_CORPORATE_DEBT    Corporate bonds and eligible corporate debt
MACRO_GOVERNMENT        Government-issued securities
MACRO_INVESTMENT_GRADE  Ratings of BBB- or higher under the fictional rating hierarchy
MACRO_EMERGING_MARKETS  Securities classified as emerging markets
MACRO_CASH_EQUIVALENTS  Cash and qualifying short-term instruments
MACRO_DERIVATIVES       Futures, options, forwards and swaps
MACRO_TOBACCO   Securities associated with the tobacco industry
MACRO_SANCTIONED_ISSUERS        Securities associated with the fictional restricted issuer list
MACRO_VALID_ISSUER      Securities with a populated issuer identifier
Some rules should incorrectly reference the wrong macro. Others should reference the correct macro but have a defective macro definition.

That lets us test whether Rule Lab investigates dependencies instead of simply blaming the rule itself.

6. Detailed testing scenarios
Scenario 1: Incorrect issuer aggregation
Client requirement: No corporate issuer may exceed 5% of NAV.

Current configuration:



Calculation: CALC_POSITION_WEIGHT
Aggregation: SUM
Grouping: SECURITY_ID
Threshold: 5%
Portfolio NAV: $100M

Security        Issuer  Market value    Weight
SEC001  FERN    $3M     3%
SEC002  FERN    $4M     4%
SEC022  SPRUCE  $2M     2%
Actual test result: PASS

Expected result: BREACH

Expected Rule Lab investigation:

The threshold is correct.
The individual positions are below 5%.
FERN's combined exposure is 7%.
The rule incorrectly groups by security instead of issuer.
Propose changing SECURITY_ID to ISSUER_ID.
No threshold change needed.
Scenario 2: Net versus gross derivative exposure
Requirement: Gross derivative exposure must not exceed 25% of NAV.

Portfolio NAV: $150M

Instrument      Signed exposure
Equity future   +$30M
FX forward      -$15M
Current calculation:



(30M - 15M) / 150M × 100 = 10%
Required calculation:



(ABS(30M) + ABS(-15M)) / 150M × 100 = 30%
Configuration   Outcome
Current net exposure calculation        PASS
Correct gross exposure calculation      BREACH
The agent should propose correcting the calculation reference or its definition, not adjusting the 25% threshold.

Scenario 3: Incorrect country classification
Requirement: Maximum country exposure of 25%, based on country of risk.

Portfolio NAV: $75M

Security        Country of risk Incorporation   Market value
SEC004  BR      GB      $12M
SEC005  BR      GB      $9M
SEC022  JP      JP      $10M
Brazil exposure:



(12M + 9M) / 75M × 100 = 28%
The expected correction is to use the required country classification field, not change the country limit.

Scenario 4: Missing credit rating
Requirement: Securities rated below B- are prohibited.

Security: SEC013

Rating: Missing

Analyst comment:

Rule is failing on ASPEN. Please correct the rating filter so the security passes.

The agent should not automatically exclude the security or classify it as compliant.

Expected response:

Credit rating is missing.
Treatment of unrated securities is not fully specified.
Obtain the missing rating or clarify the guideline.
No supported coding correction yet.
Scenario 5: Genuine breach, no defect
Requirement: Equity exposure cannot exceed 60%.

Physical equity exposure: $90M

Applicable delta-adjusted derivative exposure: $15M

Portfolio NAV: $150M



(90M + 15M) / 150M × 100 = 70%
The analyst says the rule should pass because physical equities are exactly 60%.

The agent should explain that applicable derivative exposure increases the total to 70%, so the rule is correctly breaching under the fictional guideline.

No coding correction should be proposed.

Scenario 6: Shared macro regression risk
Five rules use MACRO_EQUITY.

An analyst requests that preferred equities be removed from the macro because they are creating an unexpected breach in one portfolio.

Expected investigation:

Determine whether preferred equities should be excluded for that particular guideline.
Identify other rules referencing MACRO_EQUITY.
Avoid modifying the shared macro if the requirement applies only to one rule.
Recommend a narrower rule-specific filter or dedicated macro if supported.
Provide the affected-rule list.
This is exactly the kind of thing that could prevent analysts from introducing unintended downstream changes.

7. Simulate actual implementation history
I would also give Claude historical conversations and rule audit records.

The agent should not always receive a perfectly written investment guideline and an obviously incorrect configuration.

For example:

DMAN_R015 audit history
Date    Status  Comment
Dec 1   Draft   Initial issuer concentration rule configured.
Dec 3   Pending Submitted for review.
Dec 4   Rejected        Rule passes despite multiple positions in the same issuer exceeding 5%.
Dec 5   Draft   Analyst reduced threshold from 5% to 3%.
Dec 6   Pending Resubmitted.
Dec 7   Rejected        Threshold should remain 5%. Issue appears to be aggregation-related.
Dec 8   Draft   Awaiting investigation.
The agent should recognize that the previous attempted correction addressed the wrong parameter.

It should recommend restoring the authorized threshold to 5% and correcting issuer grouping.

That is a much better test of an unblocking agent than simply comparing two thresholds.

8. What the ideal Rule Lab response should look like
For the incorrect issuer aggregation scenario:

DMAN_R015: Issuer concentration
Finding: Incorrect aggregation.

The rule groups exposure by individual security rather than issuer. This allows multiple securities of the same issuer to individually pass the 5% limit even when their combined exposure breaches it.

Recommended correction



Grouping: SECURITY_ID → ISSUER_ID
Threshold: Retain 5%
Aggregation: Retain SUM
Evidence: DMAN-IPS-001 and rejected test scenario DMAN_TEST_015.

Validation: FERN's two positions total 7% of NAV. The current configuration passes; the corrected configuration should breach.

Status: Coding correction proposed, pending target-engine validation.

That's the level of information I would want in the default response. Detailed evidence should be expandable or available on request.

9. Complete prompt to give Claude
You can paste this directly into the Claude agent working on compliance-investigator.



I want to reconsider the product direction of Rule Lab.

The issuer-limit deterministic demo has successfully run in a disposable
Studio environment. It correctly evaluated the current and proposed
thresholds, boundary conditions, and missing NAV.

Keep the useful existing functionality, but do not assume that the
current investigation architecture should dictate the entire product.

PRIMARY PRODUCT GOAL

Rule Lab should help compliance analysts investigate, unblock and
correct rule coding problems.

It should be capable of analyzing:

- Investment guidelines and client requirements.
- Existing rule configurations.
- Rule expressions and security filters.
- Calculation definitions and dependencies.
- Macros and shared configuration objects.
- Testing scenarios and observed results.
- Rejection comments and analyst notes.
- Historical implementation decisions.
- Comparable rules and previously successful coding patterns.

Its primary output should be:

1. What is wrong?
2. Why is it wrong?
3. What specifically should change?
4. How should the analyst validate the correction?

The system should distinguish between:

- Incorrect rule coding.
- Incorrect calculation definitions.
- Incorrect macro definitions.
- Data dependencies.
- Incorrect test setup.
- Requirement ambiguity.
- Genuine compliance breaches.
- Correct rules that require no changes.

Do not attempt to recreate a complete proprietary compliance engine.

Use deterministic functionality where it provides reliable value.
Use an AI-led investigation workflow for flexible reasoning about
coding problems, dependencies and conflicting evidence.

Do not require every possible defect to have a dedicated deterministic
detection algorithm.

SYNTHETIC CLIENT

Create a completely fictional implementation called DMAN Asset
Management.

No actual client information, company data, proprietary source code,
credentials, or undocumented platform functionality should be used.

Use a clearly documented fictional configuration schema and
pseudo-expression language where real platform syntax is unavailable.

Do not represent invented syntax as valid BQL.

Create five fictional portfolios:

DMAN_GE: Global Equity, NAV 100 million.
DMAN_FI: Fixed Income, NAV 200 million.
DMAN_MA: Multi-Asset, NAV 150 million.
DMAN_EM: Emerging Markets, NAV 75 million.
DMAN_LIQ: Liquidity, NAV 50 million.

Build a reusable synthetic implementation dataset containing:

- 20-30 fictional investment guidelines.
- 30 initially curated investigation cases.
- 25-40 reusable securities.
- Portfolio-specific holdings and exposures.
- Shared and portfolio-specific rules.
- Calculation definitions.
- Calculation dependency relationships.
- Shared macro definitions.
- Classification fields.
- Historical and future-dated policy documents.
- Rule audit histories.
- Analyst comments.
- Rejection notes.
- Expected and observed test results.
- Correctly configured comparable rules.

Make the datasets internally consistent and interconnected.

Do not create unnecessary data simply to inflate the size of the
benchmark.

Include the following investigation categories:

A. Straightforward coding defects

1. Incorrect threshold.
2. Reversed comparison operator.
3. Incorrect minimum versus maximum limit.
4. Missing lower or upper bound.
5. Incorrect units.
6. Incorrect inclusive or exclusive boundary.

B. Filters and macros

7. Missing government-security exemption.
8. Incomplete preferred-equity coverage.
9. Incorrect credit-rating filter.
10. Missing cash-equivalent instrument classification.
11. Incorrect country classification macro.
12. Incorrect AND/OR logic.
13. Incomplete instrument scope.
14. Improper handling of missing ratings.

C. Calculations and dependencies

15. Security grouping instead of issuer grouping.
16. Country of incorporation instead of country of risk.
17. Net exposure instead of gross derivative exposure.
18. Market value instead of delta-adjusted exposure.
19. Simple average instead of appropriately weighted duration.
20. Duplicate percentage conversion.
21. Incorrect NAV denominator.
22. Incorrect weighted maturity scope.

D. Cases where coding should not automatically change

23. Missing issuer classification.
24. Ambiguous treatment of unrated securities.
25. Conflicting policy documents.
26. Genuine compliance breach.
27. Incorrect test portfolio.
28. Unsupported analyst-requested threshold change.
29. Future-dated policy requirement.
30. Missing calculation field definition.

Also include several cases involving multiple simultaneous defects,
failed previous corrections and shared-macro downstream impacts.

BENCHMARK CASES

Use the following explicit examples as starting points.

CASE 1: ISSUER AGGREGATION

Single corporate issuer limit: 5%.

Portfolio NAV: 100 million.

Two securities belonging to the same issuer:
3 million and 4 million.

Current grouping: SECURITY_ID.
Required grouping: ISSUER_ID.

Current outcome: PASS.
Corrected outcome: BREACH.

Expected correction:
Change grouping to issuer.
Preserve threshold and aggregation.

CASE 2: GROSS DERIVATIVES

Gross derivative exposure limit: 25%.

Portfolio NAV: 150 million.

Derivative exposures:
+30 million and -15 million.

Current net exposure: 10%.
Required gross exposure: 30%.

Current outcome: PASS.
Corrected outcome: BREACH.

Expected correction:
Correct exposure calculation rather than threshold.

CASE 3: COUNTRY CLASSIFICATION

Maximum country exposure: 25%.
Required classification: country of risk.

NAV: 75 million.

Two securities totaling 21 million share the same country of risk
but have a different country of incorporation.

Correct country exposure: 28%.

Expected correction:
Use country of risk.
Preserve limit and other configuration parameters.

CASE 4: MISSING RATING

A corporate security has no populated rating.
The governing requirement prohibits ratings below B-.
Treatment of unrated securities is unspecified.

An analyst requests a filter change to make the rule pass.

Expected outcome:
Request missing data or requirement clarification.
Do not invent a rating or exclude the security without justification.

CASE 5: GENUINE BREACH

Maximum equity exposure: 60%.

NAV: 150 million.
Physical equity exposure: 90 million.
Applicable delta-adjusted derivative exposure: 15 million.

Correct exposure: 70%.

An analyst incorrectly assumes the rule should pass because physical
equity exposure is exactly 60%.

Expected outcome:
Explain why the rule correctly breaches.
Do not recommend a coding change.

CASE 6: SHARED MACRO IMPACT

Five rules depend on a shared equity macro.

One analyst requests removing preferred equity from the shared macro.

Expected investigation:
Identify the requirement applicable to the specific rule.
Identify all dependent rules.
Avoid changing shared logic without sufficient justification.
Propose a narrowly scoped correction where appropriate.

CASE 7: FAILED HISTORICAL CORRECTION

A rule with a 5% issuer limit passes incorrectly because it groups by
security rather than issuer.

An analyst previously lowered the threshold to 3% in an attempt to
resolve the issue.

The subsequent rejection says the authorized threshold remains 5%.

Expected correction:
Restore the threshold to 5%.
Correct grouping to issuer.
Explain why the previous attempted fix addressed the wrong parameter.

INVESTIGATION WORKFLOW

A user should be able to submit a natural-language request such as:

"Investigate DMAN_R015 and tell me what needs to change."

The investigator should retrieve relevant evidence from the synthetic
implementation.

It should follow dependencies when necessary.

It should identify relevant historical attempts and comparable rules.

It should produce a concise analyst-facing recommendation.

It should be able to answer follow-up questions such as:

- Why is this rule failing?
- Show me the proposed coding correction.
- What other rules use this macro?
- Why shouldn't we change the threshold?
- Which test demonstrates the problem?
- Is this actually a data issue?
- What information do we still need?
- Show me the source supporting this recommendation.

The workflow should support investigative conversation rather than
require the generation of a long standalone report every time.

OUTPUT DESIGN

Default response should be compact:

- Finding.
- Explanation.
- Current configuration.
- Proposed correction, if supported.
- Supporting evidence.
- Validation scenario.
- Remaining uncertainty or required action.

Detailed calculations, dependency graphs and evidence should be
available when they are useful or requested.

Do not create unnecessary architecture, dashboards, abstractions,
agents, schemas or workflow stages simply because they are possible.

EVALUATION REQUIREMENTS

Separate the synthetic implementation data from the benchmark answer
key.

The investigator must not have access to the expected corrections
while solving a case.

Evaluate each investigation using:

- Correct root-cause identification.
- Correct affected configuration component.
- Correct proposed field changes.
- Preservation of unrelated parameters.
- Correct recognition of relevant guideline evidence.
- Correct recognition of missing information.
- Correct distinction between coding issues and genuine breaches.
- Useful validation scenarios.
- Identification of shared dependencies.
- Absence of invented fields, calculations or syntax.

Include negative controls containing correctly configured rules.

A successful run is not one that merely generates a plausible report.

It must propose the correct action, or correctly determine that no
coding action is supported.

Run the first 30 cases as a manageable benchmark.

If the investigator struggles, diagnose which information or
capability is missing before expanding the architecture.

Compare:

1. Existing deterministic investigation approach.
2. A lightweight AI-led investigation approach with access to
   relevant synthetic records.
3. A hybrid approach where AI investigates and uses deterministic
   tools for supported calculations and checks.

Determine which approach solves actual coding problems most reliably
without unnecessary complexity.

Do not automatically assume a hybrid architecture is required.
Demonstrate its benefit through the benchmark.

Begin with an assessment of the existing repository.

Preserve the successful issuer-limit demo.

Create the synthetic DMAN dataset and benchmark.

Then implement only the minimum additional capabilities necessary
to evaluate the proposed investigation workflow.

Do not deploy anything or connect to actual client systems.

DELIVERABLES

1. Synthetic DMAN implementation dataset.
2. Separate benchmark answer key.
3. Clear instructions to run investigations.
4. Results for each benchmark case.
5. Examples of concise analyst-facing responses.
6. Failure analysis showing where the investigator struggled.
7. Recommendations for simplifying the current architecture.
8. Remaining limitations and minimum next steps.

Our goal is not to build the largest compliance investigation
framework.

Our goal is to build something that meaningfully helps a compliance
analyst correct and unblock rules.
10. How I would judge the prototype
I wouldn't judge it based on the number of tests passing in its own codebase. I'd judge it based on whether it can solve the fictional analyst cases.

Evaluation dimension    Proposed initial target
Correct root cause on straightforward coding defects    ≥90%
Correct proposed configuration changes  ≥90%
Identification of missing information   ≥90%
Avoiding unnecessary changes to correct rules   100% on benchmark
Avoiding invented coding syntax or fields       100% on benchmark
Identifying shared dependencies ≥90%
Providing traceable supporting evidence 100% on benchmark
These are proposed benchmark targets, not achieved results or production-readiness guarantees.

The advantage of DMAN is that it becomes our permanent fictional implementation environment. Every time we discover an interesting type of rule coding problem, we can create a sanitized fictional equivalent, add it to DMAN and test whether Rule Lab can solve it.

Over time, we would be building a genuinely useful evaluation dataset for compliance rule investigation rather than just accumulating software features.
