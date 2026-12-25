# Review example

This is based on a real review finding from my work. File names, line numbers and details are changed, and no client code is shown.

## MUST

1. **The card can show "No contact stop" after the server has already returned one.** The card takes its first `stopped` value from the list row. The fresh GET response goes to `ContactStop`, but the component uses only the reason text from it. If a stop was added after the list was loaded, the card ignores it and still shows the call and email buttons. (`ContactCard.tsx:163`, `ContactStop.tsx:65`)

   **Reproduce:** open the list with a contact that has no stop. In a second session, add a stop to this contact. In the first session, open the card without reloading the list. The GET response has the stop, the card does not show it.

   **Fix:** keep one stop state in the card for the text, the reason and the buttons. Update it from the GET response and from the save response. A late GET must not overwrite a change the user has just saved. Test both orders.

## SHOULD

1. **A failed GET is easy to miss.** The error text is inside a collapsed section. Show it next to the stop reason, with a retry button. Check it with a 503 response.

## OK

- The list and the card use the same set of fields. Checked in code.
- Private fields are no longer in the list response. Checked in code and in the test for the field list.
- Tests were not run in this review, the sandbox is read-only.

## Why this one matters

The bug needs two sessions and a certain order of events, so it is easy to miss when you click through one screen. It also has a real cost: someone calls a person who asked not to be called.
