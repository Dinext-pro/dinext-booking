# Configure Dinext Booking

## Start with one location

1. Create a real Company and Location in ERPNext if needed. As a Booking Administrator, open **Booking Configuration → Booking Settings → Set up a location**. Your account needs Select or Read access to the ERPNext Company and Location records. The setup dialog shows which permission is missing.
2. Select the company and location, check the suggested types and enter a unique resource code. The code becomes the display name if you leave it blank. A location inherits the site time zone unless its parent specifies another one.
3. To let everyone with the **Booking User** role book here, enable the checkbox before creating the resource. This grants View and Book only at the selected location, excluding children. For a smaller audience leave it unchecked and grant those operations to selected users or groups in **Location Access**.
4. Give authorized accounts the Booking User role. The **Dinext Booking User** role profile contains only this role. Use it for a new account or add the role individually to preserve existing roles. No Employee record is required. Open **My Bookings** and choose the resource from the list.

## What installation provides

The **Basic Dinext Profile** exposes all 30 site rules. The standard time step is 15 minutes, the booking horizon is 90 days and the reminder is 30 minutes before the start. Specific rules take precedence.

| Resource type | Default rules |
|---|---|
| Desk | 30 minutes to 12 hours, up to 30 days ahead, check-in required |
| Meeting Room | Up to 8 hours, 15 minutes after each booking, check-in required |
| Parking Space | At least 30 minutes, up to 30 days ahead |
| Portable Equipment | 30 minutes to 7 days, up to 60 days ahead, 15 minutes for preparation and return |

The catalog includes Office, Floor, Zone and Parking Area, plus optional filterable characteristics. The site language determines initial names. All records can be edited. Each event starts with an internal Desk notification for system users. Disable its rule to silence it. Email and Raven require explicit configuration.

The upgrade runs once. It preserves the selected site policy, existing types and their bindings, disabled records, channel choices and permissions. **Import office template** remains available for explicit location overrides. It skips existing bindings. The app never creates physical inventory, floor plans or user accounts on installation.

## Customize the setup

1. For additional locations, link ERPNext locations to companies, time zones and optional holiday lists in **DN Booking Location**.
2. Adjust types, capabilities and characteristics under **DN Resource Type Feature**. Add resources in Desk or through Frappe Data Import.
3. Create policy rules and bindings for the site, company, location, type or individual resource. The policy resolver uses the most specific applicable setting. Use **Set** with a value, **Disable** to override inherited switches and no row to inherit a setting.
4. Assign standard or site-specific roles. Map their operations in **DN Booking Settings**, then create explicit **DN Booking Grant** rules for users, groups or another supported subject. A role specifies a capability and a grant specifies its territory. Verify a test account before opening the portal.
5. In **Booking Plan Editor**, choose a location, create a draft and upload an image or PDF page. Add and bind markers, then publish. Upload a separately prepared background if a floor drawing contains restricted areas.
6. Configure groups and permissions for resources that require approval. Booking creates tasks in Dinext Common. Configure channels and optional apps in the app settings and notification rules. Keep the default availability checks enabled.

Open **My Bookings** in Desk. The `/booking` link opens Desk for System Users and the portal for Website Users. A pin on the plan and a badge in the list identify resources assigned to you or your group. Open the resource card to release it temporarily or withdraw a release. Check **Equipment in my custody** for issued items.

### Who can see avatars

Open **Settings → Booking Configuration**. Check **View Occupants** access for the resources in scope. Set **Privacy Mode** on the booking location.

- **Busy Only** hides names and avatars by default.
- **Internal Team** requires both users to have an active Employee record in the location's company.
- **Allowed Groups** requires both users to belong to the specified group. This option also works for users without an Employee record.

For confirmed or checked-in bookings overlapping the selected interval, the plan shows the person the booking is for. Initials appear when a public local photo is unavailable. For multiple occupants during the interval, open the resource card to see their names.

### Operations

Managers use **Booking Operations** for status, occupancy reports and equipment issue and return.

Back up the database and private files together before upgrades. Use a temporary CI site for clean installation, backup restore and destructive tests. Only synthetic data may be included in the repository.
