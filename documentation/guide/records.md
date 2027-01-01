# Records

Records are structured data with fields you define: contacts, deals, stock, anything that is a row of typed values rather than a task or a note. This page shows how to define a record type, add and edit records, find and lay them out, handle records that break a rule, and let agents work with them.

## Records and items

| | Items (tasks and notes) | Records |
|---|---|---|
| Shape | A title, text and fixed properties | The fields you define for the type |
| Where they live | Local, or synced from a source | Always on this server, in a project |
| Where they show | Today, Inbox, Tasks, Notes, projects | The **Records** page and its tables, and the Records group in [search](search.md) |
| Checked against | Fixed rules | The record type's own rules |

A record can be linked to items (for example, a contact to the tasks about them) and can carry comments.

## Define a record type

1. Open **Records**.
2. Under **Project for a new type**, pick the project the type belongs to.
3. Press **New record type**.
4. Optional: under **Start from**, pick a template (**Contacts**, **Deals** or **Items**) or **Import CSV…** to make one field per column of a CSV file. The rows are not imported as records: NotesMCP reads up to 200 of them to guess each field's kind (a column of numbers becomes a **Number** field, of `YYYY-MM-DD` dates a **Date** field, of a few repeated words a **One of a list** field). Check the kinds it picked before saving; you can change everything.
5. Fill in:
    - **Name**: 1 to 100 characters, not counting spaces at the start and end. It cannot be changed after the type is created.
    - **What it is**: a sentence on what the records are for. Agents read it.
    - **When a record breaks the rules**: **Save it and report the problem** (report mode) or **Refuse it** (enforce mode). See [Records that break a rule](#records-that-break-a-rule).
6. Add fields with **Add field**. For each one set:
    - **Field**: its name: lower-case letters, digits and `_`, starting with a letter, up to 64 characters. A name typed with spaces or capitals, such as "Renewal date", is stored as `renewal_date`.
    - **Kind**: see the table below.
    - **Required**: a record must have a value for it.
    - **In lists**: shown in the table's compact rows (up to 5 fields).
    - **Identifies a record**: never added twice. A record with the same values in these fields is the same record. Ticking it also makes the field required.
    - **Details**: the kind's own settings, such as a list's options or a money field's currency.
7. Press **Save**.

### Field kinds

| Kind in the editor | Stored as | Holds |
|---|---|---|
| Text | `text` | Text; can be long (several lines). Can have a minimum and maximum length and a pattern |
| Number | `number` | A number; can have a minimum and maximum |
| Yes or no | `boolean` | True or false |
| Date | `date` | A day |
| Date and time | `datetime` | A moment. A value typed without a time-zone offset is read in the server's time zone |
| Web address | `url` | A URL |
| Email address | `email` | An email address |
| Money | `money` | An amount and a three-letter currency code (such as EUR). The field can fix one currency, or let each record name its own |
| Percent | `percent` | A percentage, shown with 0 to 4 decimals |
| One of a list | `enum` | One of the options you list |
| List | `list` | Several values of one kind: text, number, yes or no, or date |
| Link to a record | `reference` | A record of another type in the same project, or several |
| Group of fields | `object` | Named sub-fields |

**In lists** cannot use a List, a Group of fields or a long Text field. **Identifies a record** works on Text, Number, Date, Date and time, One of a list, Link to a record (one record only), Web address and Email address.

### Limits

| Limit | Value |
|---|---|
| Fields per type | 60 |
| Record types per project | 50 |
| Fields nested inside each other | 10 levels |
| One record | 64 KB |

## Change a record type

Open the type's table and press **Schema**. Change the fields, the mode or what it is, and press **Save**. Each save is a new version, listed under **History** with who made it.

- An edit that would make existing records break a rule asks you to confirm first.
- Renaming a field keeps its values.
- Removing a field that holds values asks whether to keep the values (hidden) or delete them.
- **Archive type…** hides the type and all its records. It is refused while another type links to it, and a restore is refused while an active type has its name.

## Add and edit records

1. Open the type's table from **Records**.
2. Press **New record**. The form is built from the type's fields.
3. Fill it in and save. If required fields are empty, the form says so; save again to send the record as it is.

Open a record to see all its fields, its comments and its **History**. The record page has **Edit**, **Archive** (or **Restore**) and **Delete…**.

To be told when a record is created, changed, archived, restored or deleted, for example when a deal's stage becomes Won, add an [automation](automations.md#conditions); to send the change to another program, a [webhook](webhooks.md).

## Find, sort and filter records

On a type's table:

- **Search records** finds words in the text fields.
- **Filter** adds conditions on fields. Text, web address and email fields offer contains, equals and not equals; numbers, dates, date and times, money and percents add greater and less than; yes or no, one of a list and links offer equals and not equals. A money field that lets each record pick its currency cannot be filtered or sorted.
- **Display** sets:
    - **Layout**: **Table** or **Board** (offered when the type has a One of a list field). A board has one column per option, and **Board columns by** picks the field when there are several.
    - **Sort**: one field, ascending or descending. Long text, lists, groups of fields and links cannot be sorted.
    - **Columns**: which fields show, and their order.
- **Save current view…** in Display keeps the sort, filters, columns, search and layout under a name. Saved views show as tabs above the table; a type keeps up to 30.

### Change many records at once

Tick records (or press ++x++ on a row; with ++shift++, every row up to it). The bar that appears has **Select all**, **Set field…**, **Archive**, **Delete…** and **Clear**. Records that could not be changed stay selected, each with its reason in its row, and the toast offers **Undo** for what changed.

## Records that break a rule

A record breaks a rule when a value does not fit its field: a required field is empty, a number is out of range, a value is not one of the options, and so on. What happens depends on the type's mode:

=== "Report (Save it and report the problem)"

    The record is saved. The table shows a chip such as "3 records break a rule"; press it to list them. Each broken rule is shown under its field on the record's page.

=== "Enforce (Refuse it)"

    The record is not saved. The form shows each error under its field. An agent gets a `422` error listing each problem with its `path`, `rule`, `expected`, `received` and, for options, `options`.

## For AI agents

Agents work with records through these MCP tools:

| Tool | What it does |
|---|---|
| `list_record_types` | The record types of a project; with `type_name`, that type's full definition and version |
| `create_record_type` | Define a type in a project: a `definition` with `name`, `purpose`, `fields`, `key_fields`, `summary_fields` and `mode` |
| `update_record_type` | Replace a type's definition (send the version you read as `expected_version`), or change its mode or archive it |
| `find_records` | Read records in small pages, with `filters`, `q`, `order_by`, `include` and a `cursor` |
| `write_record` | Create or change one record. `upsert: true` creates or updates by the type's identifying fields; `idempotency_key` makes a retry safe |
| `bulk_records` | Set a field on, archive, restore or delete up to 1,000 records, by ids or by filters |
| `write_comment` / `list_comments` with `record_id` | Comment on a record, and read its comments |
| `create_link` / `delete_link` with `from_record_id` | Link a record to an item |

A single read returns at most 20,000 characters (`NOTESMCP_RECORDS_MAX_RESPONSE_CHARS`); a larger answer comes back empty with a hint naming the filter or limit to add, or, with `fit: true`, as many rows as fit.

Writes refused for breaking a rule are logged, and the log keeps them for 30 days (`NOTESMCP_RECORDS_FAILURE_RETENTION_DAYS`).

## On the phone

The [phone app](../getting-started/phone.md) reads and writes records through a form built from the record type's definition.

Record types, their versions, records and their links to items are part of the [export](export.md).
