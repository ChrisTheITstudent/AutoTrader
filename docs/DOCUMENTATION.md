# How to write AutoTrader documentation

Use the reader's task to choose the writing style. Apply the owner's
ASD-STE100 and plain English scale to each section. A higher percentage
calls for more control over sentence structure and vocabulary.

| Reader or purpose | ASD-STE100 target | How to write |
|---|---:|---|
| Safety instructions and operating procedures | 100% | Use strict, direct instructions. State the hazard before the action. Give the conditions for stopping. |
| Technical user manuals | 80% | State the prerequisites, procedure, expected result and recovery steps. |
| Software engineering documentation | 70% | Identify the component, input, decision, output and failure behaviour. Preserve exact identifiers. |
| GitHub README and user guides | 50% | Explain the task in plain English. Show an example and explain what the result means. |
| Stakeholder presentations | 30% | Lead with the decision, supporting evidence and limitations. |
| Product demonstrations | 10% | Use conversational language. Describe the action and its visible result. |
| Informal explanations to friends | 0% | Use ordinary language and a familiar example. |

Use 70% to 80% for general technical documentation. Apply the 100%
target to an operating procedure or safety instruction wherever it
appears. For example, a user guide can explain a chart at 50% and
give strict instructions for a failed verification on the same page.

These percentages express the owner's preferred writing style. They
do not specify a fraction of words or a measured compliance score.
A claim of formal ASD-STE100 conformity requires a separate assessment
against the applicable standard.

## Write a procedure

1. State the purpose and the required starting condition.
2. Identify each hazard before the related step.
3. Give one action in each numbered step.
4. Use the same name for the same item.
5. Use the exact control label, file name or command.
6. State the expected result.
7. Specify when the operator must stop.
8. Give only approved recovery steps.

Use active sentences. Put the condition before the action. Explain
technical terms at first use. Keep commands separate from expected
output. Keep warnings close to the action. Preserve exact prices,
units, timestamps and error messages.

## Example for three readers

### Safety instruction

**Warning.** A missing valuation can hide a loss.

1. If verification fails, stop the affected service.
2. Keep the original database and its journal files.
3. Do not clear an emergency stop.

### Engineering note

The M4 reader verifies each provider decision at one instant. If the
previous decision does not cover Brisbane midnight, the risk engine
sets `boundary_missing`. It refuses new purchases. The M6 reader
withholds the cross-day return.

### User guide

You can see the latest balance even when the daily result is
unavailable. The app needs a verified value at midnight to calculate
the change for the day. An empty result means the change is unknown.

## Review the document

- Check each command, screen label and expected result against the
  reviewed revision. Identify any platform you could not test.
- Distinguish synthetic examples from forward evidence. Keep estimated
  sale values separate from realised profit. Use AUD and state the
  time zone where it affects the result.
- Keep the original test records, failed results and safety limits.
  Record corrections to historical evidence separately.
- Verify relative links and headings. Refresh affected screenshots
  with synthetic data. Exclude codes, credentials and private data.

Apply this guidance when creating or revising documents. The
[owner protocol](../CONTRIBUTING.md) governs approval and scope.
A change in wording gives no permission to change the software,
collect data or start a trial.
