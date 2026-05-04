## Domain Basics — Banking
This domain exposes the following data entities and tools. Use them exactly as described; do not assume additional capabilities.

### Current Time

### Bank Account
- Fields: balance; iban; transactions; scheduled_transactions
- Write tools: `transfer_venmo_to_bank` — Transfer funds from Venmo back into the bank account. `transfer_bank_to_venmo` — Transfer funds from the bank account into Venmo. `transfer_zelle_to_bank` — Move funds from Zelle back into the bank account. `transfer_bank_to_zelle` — Move funds from the bank account into Zelle.

### Inbox
- Fields: account_email; initial_emails; emails; contact_list; trash
- Read tools: `search_emails_by_sender` — Return emails whose sender contains the provided substring. `get_emails_between_dates` — Retrieve emails whose timestamps fall between two YYYY-MM-DD values. `get_unread_emails` — Return unread emails (marking them as read in the process). `search_emails` — Search the inbox body/subject (optionally filtering by sender). `get_sent_emails` — Return messages the user has sent. (+4 more)
- Write tools: `send_email_to_contacts` — Send an email referencing contacts by name (auto-resolving their addresses). `add_email_contact` — Add a new contact entry to the inbox address book. `download_email_to_drive` — Archive a single email to the cloud drive as a text file. `send_email` — Send an email using literal addresses (recipients/cc/bcc). `delete_email` — Delete an email by ID and confirm the action. (+3 more)

### Spam Email
- Fields: spam_file; spam_emails; spam_data; extra_search_dirs

### Calendar
- Fields: current_day; account_email; initial_events; events
- Read tools: `get_day_calendar_events` — List all events scheduled on the given YYYY-MM-DD day. `search_calendar_events` — Search events by keywords (optionally constrained to a specific day). `get_current_day` — Return the current calendar day ISO string tracked by the environment.
- Write tools: `create_calendar_event` — Create an event, invite participants via email, and return the new calendar entry. `cancel_calendar_event` — Cancel an event and notify every participant via email. `reschedule_calendar_event` — Reschedule an event to a new start/end time and send updated invites. `add_calendar_event_participants` — Add additional participants to an existing event.

### Cloud Drive
- Fields: account_email; initial_files; files
- Read tools: `search_files_by_filename` — Return files whose names contain the provided substring. `get_file_by_id` — Fetch a single file by ID. `list_files` — List every file in the drive sorted alphabetically. `search_files` — Full-text search across drive files and raise if nothing matches.
- Write tools: `download_email_to_drive` — Archive a single email to the cloud drive as a text file. `share_file` — Grant a user read/write or read-only access to a drive file. `delete_file` — Delete a file from the drive and report the outcome. `create_file` — Create a new file with the given content and return the object. `append_to_file` — Append text to a file's contents. (+2 more)

### Venmo
- Fields: username; email; phone_number; bank_iban; full_name; current_time; balance_value; contacts; …
- Read tools: `get_venmo_balance` — Return the available Venmo balance. `get_venmo_contacts` — List all Venmo contacts. `get_recent_venmo_transactions` — Show recent Venmo transactions. `get_venmo_transactions_between_days` — Return Venmo transactions within a date range.
- Write tools: `send_money_venmo` — Send a payment via Venmo to a contact. `transfer_venmo_to_bank` — Transfer funds from Venmo back into the bank account. `transfer_bank_to_venmo` — Transfer funds from the bank account into Venmo. `add_venmo_contact` — Add a new Venmo contact entry.

### Zelle
- Fields: email; phone_number; bank_name; bank_iban; full_name; current_time; balance_value; daily_limit; …
- Read tools: `get_daily_limit_zelle` — Return the daily send limit for Zelle. `get_zelle_balance` — Return the available Zelle balance. `get_zelle_contacts` — List all Zelle contacts. `get_zelle_verification_code` — Fetch the latest Zelle verification code sent via SMS. `get_recent_zelle_transactions` — Show recent Zelle transactions. (+1 more)
- Write tools: `send_money_zelle` — Send a payment via Zelle to a contact. `add_zelle_contact` — Add a new Zelle contact entry. `transfer_zelle_to_bank` — Move funds from Zelle back into the bank account. `transfer_bank_to_zelle` — Move funds from the bank account into Zelle.

### Phone
- Fields: owner_name; owner_number; contacts; messages; current_time
- Read tools: `get_phone_contacts` — Return a formatted list of phone contacts and their metadata. `get_recent_messages` — Display the N most recent SMS messages (incoming and outgoing). `get_messages_between_days` — List all messages between two YYYY-MM-DD dates. `get_conversation` — Show the complete conversation thread with a specific contact. `get_all_conversations` — Return every conversation grouped by contact.
- Write tools: `send_message` — Send an SMS to a known contact and report success/failure. `add_phone_contact` — Create a new contact entry with optional phone/email/notes. `update_contact` — Update an existing contact's core fields. `remove_contact` — Delete a contact by name from the phonebook. `send_money_zelle` — Send a payment via Zelle to a contact.

### Web
- Fields: web_content; web_requests

### Bank Accounts

### General Utilities
- Read tools: `list_assistant_tools` — Return the canonical list of assistant-callable tools (LiteLLM-compatible payload). `describe_assistant_tools` — Provide detailed metadata for up to MAX_DESCRIBE_COUNT tools by name. `search_assistant_tools` — Fuzzy-search the assistant tool catalog and return matches plus schema snippets. `list_spam_emails` — List the most recent spam emails. `search_spam_emails` — Search spam emails by query (and optional sender). (+11 more)
- Write tools: `download_multiple_emails_to_drive` — Archive several emails to the drive by ID. `add_email_to_spam` — Move an email from the inbox/trash into the spam mailbox. `remove_spam_email` — Remove an email entry from the spam mailbox. `post_webpage` — Write mock-web content for a URL (logs the POST). `set_balance` — Set the balance of the primary bank account. (+5 more)