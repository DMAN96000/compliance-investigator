# Rule Lab: analyst investigation workflow

## Goal

Build a read-only investigator that helps an analyst unblock an incorrect or rejected rule. Given a requirement, the current rule and related definitions, and an observed result or rejection, answer four questions: **What is wrong? What evidence proves it? What exactly should change or be clarified? How should the analyst retest?**

The existing issuer-limit demo proves the evaluator can calculate and test known inputs. It does not establish that Rule Lab can diagnose which part of a rule is wrong. This feature should distinguish a coding error from missing or conflicting data and give the analyst a specific next step. It should not recreate a compliance engine or replace the official result.

## Start here

- Base implementation: `de4a79192b6b647cf432ca17b7862d6c9e3af2da`. Inspect `CLAUDE.md`, the README, the existing CLI and investigation/agent/evidence paths before editing.
- Reuse the ingestion, evidence citations, deterministic evaluator and reporting. Check whether the existing agent/tool interfaces suffice before adding a provider, pipeline, store or UI. Keep the current offline CLI usable.
- Let the investigator choose which read-only evidence to inspect and propose the smallest supported correction. Use deterministic helpers for arithmetic, scope/filter comparisons and fixture replays. A model proposes; validated evidence supports the recommendation. Do not let the model invent source IDs, field names, syntax or observed results.
- Do not implement real platform syntax or connect to a live system in this patch. Use a small explicitly fictional rule representation or the existing supported expression format. Any eventual work integration and private reference retrieval must be separate and approved.
- No work documents, proprietary syntax examples, client/source data, internal URLs, account identifiers or credentials are in this handoff. All cases and labels below are invented for local tests. No external model is required for automated tests.

## Analyst-facing result

Start with a short card or CLI summary. Keep detailed calculations and raw traces behind a detail view or in the existing report.

1. **Issue and decision:** `PROPOSE_CHANGE`, `HOLD` or `LEAVE_AS_IS`. If evidence is missing or conflicts, identify the exact fact to resolve.
2. **Why:** Cite the specific supplied requirement, the configuration used and, where relevant, the observation. Use stable case-local IDs and check that every citation belongs to that case and actually supports the claim.
3. **Action:** Show the exact proposed change in fictional syntax or a structured field diff, and what stays the same. If no change is supported, name one next lookup or clarification. Propose only; never apply.
4. **Retest:** Include one expected flag and one expected non-flag where applicable, plus relevant missing-data behavior. Separate expected outcomes from actually executed checks. Show before/after only when the tool ran both.

## First scenario: wrong rating level

Fictional rank scale: A=1, B=2, C=3. Higher is weaker. Policy flags positions with a **security** rating weaker than B. It does not say to fall back to issuer rating.

| Input | Invented evidence |
| --- | --- |
| POLICY-01 | Evaluate security credit rank; a rank greater than 2 flags. |
| CONFIG-01 | Current rule: `FIELD_ISSUER_RANK > 2`. |
| DICT-01 | `FIELD_SECURITY_RANK` measures the security; `FIELD_ISSUER_RANK` measures its issuer. |
| OBS-01 | Same issuer, issuer rank 1. Security LARK-1 has rank 1; LARK-2 has rank 3. Current rule flags neither. |

Expected: cite POLICY-01, CONFIG-01, DICT-01 and OBS-01; propose changing only the operand to `FIELD_SECURITY_RANK > 2`. Preserve the limit, operator and all unrelated configuration. On replay: LARK-1 stays clear; LARK-2 changes from clear to flag. Exact rank 2 stays clear. Missing security rank is HOLD, not a fabricated pass or issuer fallback.

### Paired controls (same scenario, one change each)

- **Missing definition:** Remove DICT-01 and all other evidence mapping the security rank to a usable field. Say that the intent calls for security rank but the field mapping must be confirmed. HOLD; no proposed expression or pretend replay.
- **Conflicting definitions:** Add two equally applicable authoritative definitions that disagree about which field supplies the security rank. HOLD; cite both, name the conflict, don’t choose based on order. A record marked inapplicable cannot resolve it.
- **Correct config, missing row data:** Use the correct security-rank rule but remove LARK-2’s actual rank. Do not recommend changing the rule. HOLD the outcome and say which input is missing.
- **Correct config, expected breach:** Use the correct rule and keep both inputs. LARK-2 flags as intended. LEAVE_AS_IS and explain why the result is expected; don't invent a patch.
- **Misleading precedent:** Add a valid example for a different policy that uses issuer rank. It cannot override POLICY-01. Same result as the main scenario.

## Second scenario: false flag from filter scope

Fictional policy POLICY-02 includes corporate bonds only and flags a position over 5% of portfolio value. CONFIG-02 omits the type filter. DICT-02 defines `ASSET_KIND` values `CORP_BOND` and `MUNI_BOND`. An observed 6% municipal bond is flagged and a 6% corporate bond is flagged. A 5% corporate bond is clear.

Expected: propose adding only the `ASSET_KIND == CORP_BOND` filter; no threshold or denominator change. Retest that the 6% municipal bond is out of scope, the 6% corporate bond still flags and the 5% boundary stays clear. Without a reliable asset-kind mapping, ask for it instead of guessing. Implement this only if it can reuse the workflow and existing tools; otherwise document the gap and keep the first lane complete.

## Build and verify

1. Add or adapt one analyst-facing investigation entry point, with a documented single offline demo command. Make the wrong-rating-level case and missing-definition control work end to end before broadening.
2. Run the primary case and paired controls using scripted model replies or the existing offline provider. Where replay is supported, assert real calculated outcomes, not just report prose.
3. Include negative tests for invented or inapplicable citations, unsupported fields, and expected-versus-executed results. Preserve the current issuer demo and all earlier safety behavior. No writes beyond the disposable analysis workspace, no auto-approval and no production rule edits.
4. Run focused tests, then the full suite once at the final code SHA. Report observed results, skipped cases and limitations. If an approved live model is unavailable, mark it unverified instead of substituting a scripted result.
5. Push a separate implementation branch and report the exact SHA and demo command for independent review. Ask the reviewer to use new fictional IDs and inputs, reverse source ordering and include a tempting incomplete-evidence case. Do not merge or deploy.

Do not build 20 special-case handlers, a new dashboard, or a full syntax parser first. The success criterion: on a nontrivial case an analyst can name the smallest supported action and confidently retest it; on its incomplete twin the tool stops at the right question.
