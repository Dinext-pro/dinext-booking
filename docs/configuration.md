# Configure Dinext Booking

1. Add company locations in ERPNext **Location**. Open **DN Booking Location** and link each branch, floor or parking zone to its company and time zone.
2. Create a resource type, select its supported capabilities and add characteristics through **DN Resource Type Feature**. Create the resources manually or use Frappe Data Import. Optional office templates create editable starting policies.
3. Create policy rules and bindings for the site, company, location, type or individual resource. The policy resolver uses the most specific applicable setting. Use **Set** with a value, **Disable** to override inherited switches and no row to inherit a setting.
4. Assign standard or site-specific roles. Map their operations in **DN Booking Settings**, then create explicit **DN Booking Grant** rules for users, groups or another supported subject. A role specifies a capability and a grant specifies its territory. Verify a test account before opening the portal.
5. In **Booking Plan Editor**, choose a location, create a draft and upload an image or PDF page. Add and bind markers, then publish. Upload a separately prepared background if a floor drawing contains restricted areas.
6. Configure groups and permissions for resources that require approval. Booking creates tasks in Dinext Common. Configure channels and optional apps in the app settings and notification rules. Keep the default availability checks enabled.

Reserve resources through **Resource Booking** or the portal at `/booking`. Managers use **Booking Operations** for status, occupancy reports and equipment issue and return.

Back up the database and private files together before upgrades. Use a temporary CI site for clean installation, backup restore and destructive tests. Only synthetic data may be included in the repository.
