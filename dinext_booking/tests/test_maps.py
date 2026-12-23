from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from PIL import Image
from frappe.core.doctype.file.file import insert_managed_file
from frappe.core.doctype.file.managed import managed_file_path
from frappe.tests.utils import FrappeTestCase

from dinext_booking.access import Access
from dinext_booking.core import Conflict, change
from dinext_booking.maps import geometry, raster, service
from dinext_booking.tests.factories import grant, make_location, make_resource, make_user, map_pdf


class TestMaps(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.addCleanup(frappe.set_user, "Administrator")
        frappe.db.savepoint("booking_map_test")
        self.addCleanup(frappe.db.rollback, save_point="booking_map_test")

    @staticmethod
    def image_bytes(size=(100, 60), kind="PNG"):
        output = BytesIO()
        Image.new("RGB", size, "white").save(output, kind)
        return output.getvalue()

    @staticmethod
    def rectangle(resource, **changes):
        return {
            "shape": "rectangle", "object_key": "first", "x": 35, "y": 30, "width": 20, "height": 10,
            "resource": resource, **changes,
        }

    def draft(self, location, *, ready=True):
        scope = Access("Administrator")
        result = service.start_draft(scope, location)
        if ready:
            file = insert_managed_file(filename="synthetic-floor.png", content=self.image_bytes(),
                                       attached_to_doctype="DN Floor Plan", attached_to_name=result["id"])
            self.addCleanup(managed_file_path(file.file_url).unlink, missing_ok=True)
            change("DN Floor Plan", result["id"], width=100, height=60, background_file=file.name,
                   processing_state="Ready")
        return scope, result

    def test_MAP_01_image_conversion(self):
        for format_name in ("PNG", "JPEG", "WEBP"):
            with self.subTest(format_name=format_name):
                result = raster.raster(self.image_bytes((800, 400), format_name), 1, 200, 2)
                with Image.open(BytesIO(result)) as image:
                    self.assertEqual(image.format, "PNG")
                    self.assertEqual(image.size, (200, 100))

    def test_MAP_01_selected_pdf_page(self):
        document = map_pdf()
        png = raster.raster(document, 2, 150, 2)
        with Image.open(BytesIO(png)) as image:
            red, _, blue = image.getpixel((40, 40))[:3]
            self.assertGreater(blue, red)

    def test_MAP_02_corrupt_background_cannot_be_published(self):
        location = make_location()
        scope, draft = self.draft(location.name, ready=False)
        bad_pdf = SimpleNamespace(filename="broken.pdf", stream=BytesIO(b"%PDF-1.7\ninvalid document"))
        with self.assertRaisesRegex(frappe.ValidationError, "background could not be processed"):
            service.upload(scope, draft["id"], draft["revision"], bad_pdf, 1)
        upload = SimpleNamespace(filename="broken.png", stream=BytesIO(b"Invalid PNG image"))
        with patch("dinext_booking.maps.service.frappe.enqueue") as enqueue:
            result = service.upload(scope, draft["id"], draft["revision"], upload, 1)
        self.assertEqual(result["processing_state"], "Pending")
        self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])
        source = enqueue.call_args.kwargs["source"]
        source_path = frappe.db.get_value("File", source, "file_url")
        self.addCleanup(managed_file_path(source_path).unlink, missing_ok=True)
        service.render(draft["id"], source)
        stored = frappe.get_doc("DN Floor Plan", draft["id"])
        self.assertEqual(stored.processing_state, "Failed")
        self.assertFalse(stored.background_file)
        with self.assertRaises(Conflict) as blocked:
            service.publish(scope, stored.name, stored.revision)
        self.assertEqual(blocked.exception.code, "PLAN_BACKGROUND")
        self.assertIsNone(service.published(scope, location.name))

    def test_MAP_03_rejects_over_limit_size_pixels_and_page_count(self):
        scope, draft = self.draft(make_location().name, ready=False)
        oversize = SimpleNamespace(filename="oversize.png", stream=BytesIO(b"x" * (1024**2 + 1)))
        with patch("dinext_booking.maps.service.settings", return_value=SimpleNamespace(
            upload_limit_mb=1, pdf_page_limit=3
        )):
            with self.assertRaisesRegex(frappe.ValidationError, "upload limit"):
                service.upload(scope, draft["id"], draft["revision"], oversize, 1)
        stored = frappe.get_doc("DN Floor Plan", draft["id"])
        self.assertEqual(stored.revision, draft["revision"])
        self.assertFalse(stored.source_file)
        with self.assertRaisesRegex(ValueError, "image dimensions"):
            raster.raster(self.image_bytes((1001, 1000)), 1, 100, 3)
        with self.assertRaisesRegex(ValueError, "page count"):
            raster.raster(map_pdf(), 1, 150, 1)
        with self.assertRaisesRegex(ValueError, "page count"):
            raster.raster(map_pdf(), 3, 150, 3)

    def test_MAP_04_rotated_geometry_uses_the_original_center(self):
        for angle in (0, 45, 90, 180, 270):
            value = geometry.check_geometry(self.rectangle(None, rotation=angle), 100, 100)
            points = geometry.points_for(value)
            self.assertAlmostEqual(sum(point[0] for point in points) / 4, 35)
            self.assertAlmostEqual(sum(point[1] for point in points) / 4, 30)

    def test_MAP_07_rejects_invalid_geometry_and_overlapping_interactive_shapes(self):
        invalid = (
            self.rectangle(None, x=float("inf")),
            self.rectangle(None, x=5, rotation=45),
            self.rectangle(None, width=-2),
            {"shape": "polygon", "object_key": "invalid", "points": [[10, 10], [40, 40], [10, 40], [25, 10]]},
            {"shape": "polygon", "object_key": "invalid", "points": [[10, 10], [20, 10], [30, 10]]},
        )
        for shape in invalid:
            with self.subTest(shape=shape), self.assertRaises(frappe.ValidationError):
                geometry.check_geometry(shape, 100, 60)
        location = make_location()
        first = make_resource(location.name)
        other = make_resource(location.name, category=first.resource_type)
        scope, draft = self.draft(location.name)
        objects = [self.rectangle(first.name), self.rectangle(other.name, object_key="second", x=42)]
        saved = service.save_draft(scope, draft["id"], draft["revision"], objects, [])
        with self.assertRaisesRegex(frappe.ValidationError, "overlap"):
            service.publish(scope, draft["id"], saved["revision"])
        self.assertIsNone(service.published(scope, location.name))

    def test_MAP_08_rejects_duplicate_objects_resources_and_missing_references(self):
        location = make_location()
        resource = make_resource(location.name)
        foreign = make_resource(make_location().name)
        scope, draft = self.draft(location.name)
        shape = self.rectangle(resource.name)
        cases = (
            ("identifiers must be unique", [shape, self.rectangle(None)]),
            ("appear once", [shape, self.rectangle(resource.name, object_key="other")]),
            ("unavailable in this location", [self.rectangle("missing-resource")]),
            ("unavailable in this location", [self.rectangle(foreign.name)]),
            ("existing layer", [self.rectangle(resource.name, layer_key="missing-layer")]),
        )
        for message, objects in cases:
            with self.subTest(message=message), self.assertRaisesRegex(frappe.ValidationError, message):
                service.save_draft(scope, draft["id"], draft["revision"], objects, [])
        doc = frappe.get_doc("DN Floor Plan", draft["id"])
        self.assertEqual(doc.revision, draft["revision"])
        self.assertFalse(doc.objects)

    def test_MAP_09_stale_save_keeps_the_first_writers_geometry(self):
        scope, draft = self.draft(make_location().name)
        updated = service.save_draft(scope, draft["id"], draft["revision"], [self.rectangle(None, label="First writer")], [])
        with self.assertRaises(Conflict) as stale:
            service.save_draft(scope, draft["id"], draft["revision"], [self.rectangle(None, label="Second writer")], [])
        self.assertEqual(stale.exception.code, "STALE_PLAN")
        stored = frappe.get_doc("DN Floor Plan", draft["id"])
        self.assertEqual(stored.revision, updated["revision"])
        self.assertEqual([shape.label for shape in stored.objects], ["First writer"])

    def test_MAP_10_publish_and_restore_switch_the_authoritative_plan(self):
        location = make_location()
        resource = make_resource(location.name)
        viewer = make_user("Booking User")
        grant(viewer.name, location.name, "View")
        viewer_scope = Access(viewer.name)
        scope, draft = self.draft(location.name)
        geometry = service.save_draft(scope, draft["id"], draft["revision"], [self.rectangle(resource.name)], [])
        first = service.publish(scope, draft["id"], geometry["revision"])
        clone = service.start_draft(scope, location.name)
        second = service.publish(scope, clone["id"], clone["revision"])
        self.assertEqual(service.published(viewer_scope, location.name)["id"], second["id"])
        with self.assertRaises(frappe.PermissionError):
            service.get_background(viewer_scope, first["id"])
        service.publish(scope, first["id"], first["revision"], restore=True)
        restored = service.published(viewer_scope, location.name)
        self.assertEqual(restored["id"], first["id"])
        self.assertEqual(restored["objects"][0]["resource"], resource.name)
        self.assertEqual(frappe.db.get_value("DN Floor Plan", second["id"], "status"), "Archived")
