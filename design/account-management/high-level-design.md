# Account deletion high-level design

The Delete Account story lets an administrator remove a user's access to the system. The account is deactivated rather than permanently deleted so that historical records, such as course assignments, enrollments, office hours, and reservations, can continue to reference the original account. A deactivated account cannot log in and is excluded from the active-account list.

## Pages and navigation

| Page | What the administrator does | Result |
| --- | --- | --- |
| Accounts | Views active accounts and searches by name or email. | Displays matching active accounts and provides an action to review an account. |
| Account Details | Reviews the selected account's identifying information and chooses Delete Account. | Opens a confirmation page for that account. |
| Confirm Deletion | Reviews the account name and email, then confirms or cancels. | Confirm deactivates the account and returns to Accounts with a success message. Cancel returns to Account Details without changing the account. If the account is already inactive or no longer exists, the administrator returns to Accounts with an informational message. |

The delete action is available only to an authenticated administrator. Guests are redirected to the existing login page. Authenticated users without administrator privileges receive a forbidden response. The same authorization check is applied to both the confirmation page and the submitted deletion request; hiding the action in the interface is not considered access control.

```mermaid
flowchart TD
    A["Accounts"]
    B["Account Details"]
    C["Confirm Deletion"]
    A -->|"Select account"| B
    B -->|"Delete Account"| C
    C -->|"Confirm"| D["Deactivate account"]
    D -->|"Success message"| A
    C -->|"Cancel"| B
    C -->|"Account missing or inactive"| A
```

## Responsibilities and data

| Part | Responsibility |
| --- | --- |
| Django views and templates | Display active accounts, locate the selected account, enforce administrator access, show the confirmation page, and provide success or error messages. |
| Forms | Validate the confirmation input so that an account is changed only after an explicit confirmation. |
| Account service | Perform the deactivation operation and handle an account that is missing or already inactive. Keep the operation focused on changing account access rather than deleting related application data. |
| Database model | Reuse the existing `accounts.User` model and its inherited Django `is_active` field. No new database field or migration is required. |

## Deactivation behavior

The application sets the selected user's `is_active` field to `False`. It does not call the model's permanent `delete()` operation. Django's standard authentication backend rejects inactive users, so the account can no longer be used for a new login. The Accounts page queries active users only, so the deactivated account no longer appears as an active account.

Related records are preserved. Course assignments, enrollments, office-hour information, reservations, and other records that refer to the user remain in the database. This avoids breaking historical information or relationships elsewhere in the application. If the project later needs a permanent data-erasure workflow, that should be designed separately with its own dependency and retention rules.

The confirmation page is displayed on GET and does not modify data. The state change occurs only on a CSRF-protected POST after explicit confirmation. The operation should be atomic so a failed database write does not leave partially updated state.

## Authorization and failure handling

- Require an authenticated user before displaying account-management pages.
- Require administrator privileges on every account-list, detail, confirmation, and deletion endpoint. Use the project's administrator role consistently with its existing superuser policy.
- Return HTTP 403 for an authenticated non-administrator who attempts the operation directly.
- Redirect an unauthenticated user to login without changing any account.
- Do not allow a GET request, missing confirmation, or cancelled confirmation to deactivate an account.
- If the selected account does not exist or is already inactive, do not change any other account; return to Accounts with an informative message.
- On a database error, preserve the account's prior active state and show a failure message.

## Acceptance-test coverage

The automated tests should verify that:

- An administrator can open the confirmation page without changing the account.
- An administrator's confirmed POST changes only the selected account to inactive.
- The deactivated account cannot authenticate and is absent from the active-account list.
- Cancelling or submitting without explicit confirmation leaves the account active.
- An unknown or already inactive account is handled without changing another account.
- Anonymous GET and POST requests are redirected to login and do not change data.
- Authenticated non-administrators receive HTTP 403 for both GET and POST, and the account remains active.
- A CSRF-protected confirmation is required for a successful deletion.
- A database failure leaves the account active and permits a later retry.
- Related course, enrollment, office-hour, and reservation records remain intact after deactivation.

See the existing account models, views, and URL configuration in `Project/accounts/` for the current Django integration points. This is a high-level design; the detailed view, service, template, and test interfaces belong in the low-level design and implementation.
