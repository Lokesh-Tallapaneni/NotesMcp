# Planning your day

This page covers the pages that decide what you work on: Today, the Inbox and Upcoming, plus planning a task for a day, snoozing, and closing the day. It is for anyone who uses NotesMCP as a daily task list.

"Today", "overdue" and "due today" follow the server's time zone, set with `NOTESMCP_TIMEZONE` (by default the computer's own zone). Settings › Data shows the zone in use.

```mermaid
flowchart LR
    A[Capture] -->|no project, no date| I[Inbox]
    A -->|has a due date| U[Upcoming]
    I -->|give it a project or a date| T[Tasks]
    U -->|the day comes| D[Today]
    T -->|Plan for today| D
    D -->|Snooze| S[Hidden until later]
    S -->|time comes| D
    D -->|Close the day| N[Tomorrow]
```

## Today

Today is the page for acting. From top to bottom it shows:

| Section | What is in it |
|---|---|
| The capture box | Type a task and press **Add**. It reads dates, tags, priority and more; see [Words the capture box reads](tasks-notes.md#words-the-capture-box-reads). Not shown on a phone, which uses the **+** button |
| Due today, Overdue | Open tasks due today, then overdue ones. Up to 100 overdue tasks are listed; the count covers all of them, and a link leads to the rest on Tasks. With nothing due, the page says so in one line |
| Planned for today | Tasks you planned for today, and planned tasks from earlier days that are still open |
| This evening | Tasks planned for this evening |
| Back from snooze | Items whose snooze ended today |
| Pinned notes | Notes you pinned on the Notes page |
| Holding things up | The task at the start of the longest chain of blocked tasks, with how many tasks it holds up and an **Open map** button |

Any other section with nothing in it is not shown. A brand-new server shows a short **Get started** list instead.

Each task row has a circle to complete it and a menu with **Tomorrow** (moves the due date to tomorrow), **Pick a date…**, **Snooze…** and **Archive**.

At the bottom, a link such as "4 due in the next 7 days" opens Upcoming (shown only when something is due), **This week's figures** opens Insights, and **Close the day** reviews the day; see [Close the day](#close-the-day).

## The Inbox

The Inbox holds every open task that has no project and no due date: what you captured quickly and have not placed yet. Its badge counts them.

For each task:

- **Project** files it into a project.
- **Date** gives it a due date.
- The row's menu has **Due today**, **Not now (3 months)**, **Complete** and **Archive**.

A task leaves the Inbox as soon as it has a project or a due date. **Not now (3 months)** snoozes it for 91 days.

Keyboard: ++j++ / ++k++ move, ++m++ project, ++d++ date, ++t++ today, ++s++ not now, ++x++ complete, ++enter++ open.

When the Inbox is empty it reads "Inbox zero".

## Upcoming

Upcoming shows due dates three ways, picked with the segmented control at the top:

- **Agenda**: the next 60 days as a list.
- **Week** and **Month**: a calendar. Use **‹**, **Today** and **›** to move. In a month, a day shows three tasks and **+N more** shows the rest.

To change a task's day in **Week** or **Month**, drag it to another day, or focus it and press ++d++. A synced task whose source does not let NotesMCP change its due date cannot be moved here; change it at the source.

## Plan a task for a day

A plan says when you intend to work on a task, without making that day a deadline. A planned task appears under **Planned for today** (or **This evening**) on its day, and nothing turns overdue when the day passes: an unfinished plan stays under **Planned for today**.

To plan a task:

1. Open the task.
2. Set **Plan for** to **Today**, **This evening** or **Tomorrow**. **Not planned** removes the plan.

Rules:

- Only open tasks can be planned. Notes and done tasks are refused.
- A day in the past is refused.
- Over the API and MCP, `update_item` takes `plan` as `today`, `tomorrow` or a date such as `2026-12-01` (with `plan_evening: true` for the evening), and `null` clears it.

## Snooze

Snoozing hides an item from every list and search until a time you choose. When the time comes, it shows on Today under **Back from snooze**.

To snooze, use **Snooze** on the item page, **Snooze…** in a row's menu or the Tasks bulk bar, or press ++h++ on a focused task. The menu offers:

| Choice | Wakes at |
|---|---|
| Later today | 17:00 today (offered only when that is more than 30 minutes away) |
| Tomorrow | 08:30 tomorrow |
| Next week | 08:30 next Monday |
| Pick a date… | 08:30 on the day you pick |

The snooze time must be in the future. Snooze works on local items only.

To see what is snoozed, search for `is:snoozed`. To wake an item early, clear its snooze (`update_item` with `snoozed_until: null`). A search that finds nothing says when matches are hidden because they are snoozed or archived.

## Close the day

At the end of the day, press **Close the day** at the bottom of Today. The dialog lists:

- **Done today**: what you finished.
- **Still open from today**: tasks due or planned today that are still open, and overdue ones.
- **Set for tomorrow**: tasks due or planned for tomorrow.

When some of the open tasks were only planned (not due), **Move planned tasks to tomorrow** re-plans them for tomorrow; the toast offers **Undo**. Tasks with a due date keep it. **Done for today** closes the dialog.

## On the phone

The [phone app](../getting-started/phone.md) has the same Today, Inbox and Upcoming, and its plan menu offers **Plan for today**, **Plan for this evening**, **Plan for tomorrow** and **Remove the plan**. Its bottom bar shows up to four pages you choose (Today, Inbox, Tasks and Notes until you change them) plus Menu; hold the bar, or use Settings › Appearance, to change them.

## Reminders

Settings › Reminders turns on browser notifications for tasks that have a time, while NotesMCP is open in a tab. Give a task a time when you add it, such as `Call Sam !14:00`. The phone app sets its own reminders.
