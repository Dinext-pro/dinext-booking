# Configure Dinext Booking

1. Add company locations in ERPNext **Location**. Open **DN Booking Location** and link each branch, floor or parking zone to its company and time zone.
2. Create a resource type, select its supported capabilities and add characteristics through **DN Resource Type Feature**. Create the resources manually or use Frappe Data Import. Optional office templates create editable starting policies.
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
