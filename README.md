[Русский](README.ru.md)

<!-- dinext-presentation:start -->
<p align="center">
  <a href="https://dinext.pro"><img src="https://raw.githubusercontent.com/Dinext-pro/dinext-common/main/docs/assets/readme/dinext-logo.png" alt="Dinext" width="128"></a>
</p>
<h1 align="center">Dinext Booking</h1>

<hr>

<p align="center">Reserve workspaces, meeting rooms, parking spaces and portable equipment from a shared catalog and map.</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/Dinext-pro/dinext-common/main/docs/assets/readme/overview.png" alt="Dinext platform workspace overview" width="960">
</p>
<p align="center"><sub>Dinext platform workspace overview.</sub></p>

<p align="center">
  <a href="https://dinext.pro">Website</a> · <a href="https://docs.dinext.ru">Documentation</a>
</p>
<!-- dinext-presentation:end -->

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

In Desk, open **Booking Configuration → Booking Settings → Set up a location**. Choose the ERPNext company and location, then enter the first resource code. The basic booking profile and four resource types are ready to use. You can book from the list in **My Bookings** or at `/booking` before publishing a floor plan.

Optional app integrations depend on what is installed and enabled on the site. See [configuration and operations](docs/configuration.md).

Licensed under GPL-3.0.

## Booking emails

The Email channel uses the recipient's language for standard messages and for rendering the Email Template selected in the booking rule. Dinext Common looks up each shipped phrase in the recipient language, the site language, and English. In a custom template, use `_()` for a translatable phrase and `{{ message }}` for the localized booking message. The template also receives `booking_url` and `recipient`.
