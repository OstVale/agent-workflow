# Task: contact card must show a fresh "do not contact" status

## Goal

The contact card opens with data from the list. If someone adds a "do not contact" stop after the list was loaded, the card must show it when it opens.

## Scope

- `app/contacts/ContactCard.tsx`
- `app/contacts/ContactStop.tsx`
- their tests

## Done when

- The card uses the stop status from its own GET response.
- A late GET response does not overwrite a change the user has just saved in the card.
- Tests cover both orders of responses. At least one of them fails on the old code.
- Type check and the tests for these files pass.

## Not in this task

- List loading and pagination
- Changes to the API
