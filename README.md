[Русская версия](README.ru.md)

# Dinext Booking

Dinext Booking gives teams a shared catalog and map for reserving workspaces, rooms, parking and portable equipment. Administrators configure the resource types, access rights and policies for their site.

## Installation

Requires Dinext Platform and ERPNext v15 with Dinext Common. From an existing bench, install the app and run its migrations and asset build.

```sh
bench get-app https://github.com/Dinext-pro/dinext-booking.git
bench --site localhost install-app dinext_booking
bench build --app dinext_booking
bench --site localhost clear-cache
```

Open **Booking Settings** in Desk. Grant the appropriate Booking roles and configure access scoped to your ERPNext locations. Create resource types and resources, then publish a floor plan from the Booking workspace. The user portal is at `/booking`.

Optional app integrations depend on what is installed and enabled on the site. See [configuration and operations](docs/configuration.md).

Licensed under GPL-3.0.

## Booking emails

The Email channel uses the recipient's language for standard messages and for rendering the Email Template selected in the booking rule. Dinext Common looks up each shipped phrase in the recipient language, the site language, and English. In a custom template, use `_()` for a translatable phrase and `{{ message }}` for the localized booking message. The template also receives `booking_url` and `recipient`.
