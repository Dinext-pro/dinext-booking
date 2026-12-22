from io import BytesIO
from unittest.mock import patch

import frappe
from PIL import Image
from frappe.tests.utils import FrappeTestCase

from dinext_booking.access import Access
from dinext_booking.core import Conflict, change, insert
from dinext_booking.maps import geometry, raster, service
from dinext_booking.tests.factories import grant, make_location, make_resource, make_user


class TestMaps(FrappeTestCase):
    def test_MAP_01_image_conversion(self):
        for format_name in ("PNG", "JPEG", "WEBP"):
            with self.subTest(format_name=format_name):
                output = BytesIO()
                Image.new("RGB", (800, 400), "white").save(output, format_name)
                result = raster.raster(output.getvalue(), 1, 200, 2)
                self.assertEqual(Image.open(BytesIO(result)).size, (200, 100))

    def test_MAP_01_MAP_03_selected_pdf_page(self):
        document = BytesIO()
        first = Image.new("RGB", (100, 60), (240, 15, 15))
        last = Image.new("RGB", (100, 60), (15, 20, 220))
        first.save(document, "PDF", save_all=True, append_images=[last])
        png = raster.raster(document.getvalue(), 2, 150, 2)
        color = Image.open(BytesIO(png)).getpixel((40,40))
        self.assertGreater(color[2],color[0])
        with self.assertRaises(ValueError):
            raster.raster(document.getvalue(),2,150,1)

    def test_MAP_04_MAP_07_geometry(self):
        for angle in (0, 45, 90, 180, 270):
            value = geometry.check_geometry({"shape":"rectangle","object_key":"x","x":50,"y":50,
                                             "width":20,"height":10,"rotation":angle},100,100)
            points = geometry.points_for(value)
            self.assertAlmostEqual(sum(p[0] for p in points)/4, 50)
            self.assertAlmostEqual(sum(p[1] for p in points)/4, 50)
        with self.assertRaises(frappe.ValidationError):
            geometry.check_geometry({"shape":"polygon","object_key":"x","points":[[0,0],[10,10],[0,10],[10,0]]},100,100)

    def test_MAP_08_MAP_09_MAP_10_version_and_authorization(self):
        frappe.set_user("Administrator")
        location = make_location()
        resource = make_resource(location.name)
        editor = Access("Administrator")
        draft = service.start_draft(editor, location.name)
        change("DN Floor Plan", draft["id"], width=100, height=100, processing_state="Ready")
        data = {"shape":"rectangle","object_key":"x","x":50,"y":50,"width":20,"height":10,"resource":resource.name}
        updated = service.save_draft(editor, draft["id"], draft["revision"], [data], [])
        with self.assertRaises(Conflict):
            service.save_draft(editor, draft["id"], draft["revision"], [data], [])
        with self.assertRaises(frappe.ValidationError):
            service.save_draft(editor, draft["id"], updated["revision"], [data,{**data,"object_key":"y"}], [])
        guest = make_user("Booking User")
        with self.assertRaises(frappe.PermissionError):
            service.published(Access(guest.name), location.name)
        grant(guest.name, location.name, "View")
        self.assertIsNone(service.published(Access(guest.name), location.name))
