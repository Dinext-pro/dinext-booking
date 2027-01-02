import Konva from "konva";
import {gridPositions} from "./map_math.mjs";
import {__, call, loadMessages, post, requestId} from "./client";

const choices = "dinext_booking.api.v1.choices.";
const escape = value => frappe.utils.escape_html(String(value ?? ""));
const clone = value => JSON.parse(JSON.stringify(value));

function control(parent, df) {
    const field = frappe.ui.form.make_control({parent, df, render_input: true});
    field.refresh();
    if (df.default !== undefined) field.set_input(df.default);
    if (df.testId) field.$input.attr("data-cy", df.testId);
    return field;
}

function button(parent, fieldname, label, click, attrs = {}) {
    const field = control(parent, {fieldname, label, fieldtype: "Button", click});
    return field.$input.attr({type: "button", ...attrs});
}

class BookingPlanEditor {
    constructor(page) {
        this.page = page;
        this.objects = [];
        this.layers = [];
        this.resources = [];
        this.polygon = [];
        this.undo = [];
        this.redo = [];
        this.tool = "pointer";
        this.zoom = 1;
        this.selectedId = "";
        this.geometry = [
            {fieldname: "x", label: __("X")}, {fieldname: "y", label: __("Y")},
            {fieldname: "width", label: __("Width")}, {fieldname: "height", label: __("Height")},
            {fieldname: "rotation", label: __("Rotation")},
        ];
        this.location = page.add_field({
            label: __("Location"), fieldname: "location", fieldtype: "Link", options: "DN Booking Location",
            only_select: 1, ignore_link_validation: 1,
            get_query: () => ({query: choices + "locations", filters: {context: "editor"}}),
            change: () => this.changeLocation(),
        });
        this.location.$input.attr({"data-cy": "editor-location", "aria-label": __("Location")});
        this.version = page.add_field({
            label: __("Plan version"), fieldname: "plan_version", fieldtype: "Select", options: [""],
            change: () => this.changeVersion(),
        });
        this.version.$input.attr({"data-cy": "editor-versions", "aria-label": __("Plan version")});

        this.status = $('<div class="text-muted px-3" role="status" aria-live="polite"></div>').appendTo(page.body);
        this.error = $('<div class="text-danger px-3" role="alert"></div>').appendTo(page.body).hide();
        this.layout = $('<div class="dn-plan-editor"></div>').appendTo(page.body);
        this.sidebar = $('<div class="frappe-card dn-editor-tools p-3"></div>').appendTo(this.layout);
        this.viewport = $('<div class="frappe-card dn-editor-canvas p-3"></div>').appendTo(this.layout);
        this.inspector = $('<div class="frappe-card dn-editor-inspector p-3"></div>').appendTo(this.layout);
        this.canvasActions = $('<div class="dn-editor-buttons"></div>').appendTo(this.viewport);
        this.canvas = $('<div class="dn-konva" data-cy="plan-canvas"></div>').appendTo(this.viewport).get(0);
        this.makeTools();
        this.makeInspector();
        this.observe = new ResizeObserver(() => {
            if (this.canvas.clientWidth) this.draw();
        });
        this.observe.observe(this.canvas);
        this.render();
        this.run(async () => {
            const options = await call("choices.location_options", {context: "editor"});
            if (options.length === 1) this.location.set_input(options[0].id);
        }).then(() => {
            if (this.location.get_value()) this.changeLocation();
        });
    }

    get selected() {
        return this.objects.find(shape => shape.object_key === this.selectedId);
    }

    get readonly() {
        return this.draft?.status !== "Draft";
    }

    makeTools() {
        this.fileControls = $("<div></div>").appendTo(this.sidebar);
        this.pdfPage = control(this.fileControls, {label: __("PDF page"), fieldname: "pdf_page", fieldtype: "Int",
            non_negative: 1, default: 1});
        button(this.fileControls, "upload_background", __("Upload background"), () => this.chooseBackground(),
            {"data-cy": "editor-upload"});

        this.drawing = $("<div></div>").appendTo(this.sidebar);
        const tools = $('<div class="dn-editor-buttons"></div>').appendTo(this.drawing);
        this.toolButtons = [
            ["pointer", __("Select")], ["rectangle", __("Rectangle")], ["polygon", __("Polygon")],
            ["marker", __("Marker")], ["text", __("Text")], ["pan", __("Pan")],
        ].map(([id, label]) => [id, button(tools, id, label, () => {
            this.tool = id;
            this.polygon = [];
            this.render();
        })]);
        this.finish = button(tools, "finish_polygon", __("Finish polygon"), () => this.closePolygon());
        this.undoButton = button(tools, "undo", __("Undo"), () => this.historyStep(false));
        this.redoButton = button(tools, "redo", __("Redo"), () => this.historyStep(true));
        this.snap = control(this.drawing, {label: __("Snap to grid"), fieldname: "snap", fieldtype: "Check", default: 0,
            change: () => this.gridSpacing.toggle(Boolean(this.snap.get_value()))});
        this.gridSpacing = control(this.drawing, {label: __("Grid spacing"), fieldname: "grid_spacing", fieldtype: "Int",
            non_negative: 1, default: 10});
        this.gridSpacing.toggle(false);
        this.layerChecklist = control(this.drawing, {label: __("Layers"), fieldname: "visible_layers", fieldtype: "MultiCheck",
            options: [], columns: "1", sort_options: false, on_change: () => {
                const visible = new Set(this.layerChecklist.get_value());
                this.layers.forEach((layer, index) => { layer.visible = visible.has(String(index)); });
                this.draw();
            }});
        button(this.drawing, "add_layer", __("Add layer"), () => this.addLayer());
        button(this.canvasActions, "zoom_out", "−", () => this.zoomBy(0.8), {"aria-label": __("Zoom out")});
        this.zoomButton = button(this.canvasActions, "reset_zoom", "100%", () => {
            this.zoom = 1;
            this.render();
        }, {"aria-label": __("Reset zoom")});
        button(this.canvasActions, "zoom_in", "+", () => this.zoomBy(1.25), {"aria-label": __("Zoom in")});
        this.preview = control(this.canvasActions, {label: __("Preview plan"), fieldname: "preview", fieldtype: "Check",
            default: 0, change: () => this.render()});
    }

    makeInspector() {
        this.emptySelection = $("<div class=\"text-muted\"></div>")
            .text(__("Select an object or add a shape.")).appendTo(this.inspector);
        this.selection = $("<div></div>").appendTo(this.inspector);
        this.shapeFields = [
            {fieldname: "label", label: __("Label"), fieldtype: "Data", length: 140, testId: "shape-label"},
            {fieldname: "resource", label: __("Resource"), fieldtype: "Link", options: "DN Resource", only_select: 1,
                ignore_link_validation: 1, testId: "shape-resource", get_query: () => ({
                    query: choices + "mapped_resources", filters: {location: this.location.get_value()},
                })},
            {fieldname: "layer_key", label: __("Layer"), fieldtype: "Select", options: [""]},
        ].map(df => this.shapeControl(this.selection, df));
        this.position = $('<div class="dn-position"></div>').appendTo(this.selection);
        this.geometry.forEach(df => this.shapeFields.push(this.shapeControl(this.position, {
            ...df, fieldtype: "Float", precision: 4,
        })));
        this.shapeCommands = $('<div class="dn-editor-buttons"></div>').appendTo(this.selection);
        button(this.shapeCommands, "duplicate", __("Duplicate object"), () => this.duplicate());
        button(this.shapeCommands, "remove", __("Remove object"), () => {
            this.remember();
            this.objects = this.objects.filter(shape => shape.object_key !== this.selectedId);
            this.selectedId = "";
            this.render();
        });
        this.batchCommands = $('<div class="dn-editor-buttons border-top pt-3"></div>').appendTo(this.inspector);
        button(this.batchCommands, "place_resources", __("Place in a grid"), () => this.placeResources());
        this.create = button(this.batchCommands, "create_resources", __("Create and place"), () => this.createResources());
    }

    shapeControl(parent, df) {
        const key = df.fieldname;
        const field = control(parent, {...df, change: () => {
            if (!this.selected || this.readonly || this.busy) return;
            const input = field.get_value();
            const value = ["resource", "layer_key"].includes(key) ? input || null : input;
            if ((df.fieldtype === "Float" && !Number.isFinite(value)) || this.selected[key] === value) return;
            this.remember();
            this.selected[key] = value;
            this.render();
        }});
        // Keep the selection stable while an operator is typing a shape label.
        if (df.fieldtype === "Data") field.$input.off("input");
        return field;
    }

    async run(work, message) {
        if (this.busy) return undefined;
        this.busy = true;
        this.error.empty().hide();
        this.status.empty().hide();
        this.updateControls();
        try {
            const result = await work();
            if (message) this.status.text(message).show();
            return result;
        } catch (error) {
            this.error.text(error.message).show();
            return undefined;
        } finally {
            this.busy = false;
            this.updateControls();
            this.draw();
        }
    }

    async changeLocation() {
        clearTimeout(this.timer);
        this.resetPlan(null);
        this.version.df.options = [""];
        this.version.set_input("");
        this.resources = [];
        this.shapeFields.find(field => field.df.fieldname === "resource").$input.cache = {};
        const location = this.location.get_value();
        if (location) {
            await this.run(async () => {
                const [plans, result] = await Promise.all([
                    call("maps.list_drafts", {location}), call("resources.search", {location}),
                ]);
                this.updateVersions(plans);
                this.resources = result.resources.filter(resource => resource.capabilities.includes("Map"));
            });
        }
        this.render();
    }

    updateVersions(plans, active = "") {
        this.version.df.options = ["", ...plans.map(plan => ({
            value: plan.name,
            label: escape([plan.display_name, __(plan.status), plan.revision].join(" · ")),
        }))];
        this.version.set_input(active);
    }

    async refreshVersions(active = this.draft.id) {
        this.updateVersions(await call("maps.list_drafts", {location: this.location.get_value()}), active);
    }

    changeVersion() {
        clearTimeout(this.timer);
        const plan = this.version.get_value();
        this.resetPlan(null);
        if (plan) this.run(async () => this.resetPlan(await call("maps.get_editor", {plan})));
    }

    resetPlan(record) {
        this.draft = record;
        this.objects = record?.objects || [];
        this.layers = record?.layers || [];
        this.selectedId = "";
        this.polygon = [];
        this.undo = [];
        this.redo = [];
        this.tool = "pointer";
        this.zoom = 1;
        this.image = null;
        if (record?.processing_state === "Pending") this.pollBackground();
        if (record?.background) {
            const image = new Image();
            image.onload = () => {
                if (this.draft?.id === record.id && this.draft?.background === record.background) {
                    this.image = image;
                    this.draw();
                }
            };
            image.src = record.background;
        }
        this.render();
    }

    async newPlan() {
        return this.run(async () => {
            const plan = await post("maps.create_draft", {location: this.location.get_value()});
            this.resetPlan(plan);
            await this.refreshVersions();
        }, __("Draft created."));
    }

    chooseBackground() {
        const {id, revision} = this.draft;
        const page = Math.max(1, this.pdfPage.get_value() || 1);
        new frappe.ui.FileUploader({
            allow_multiple: false, as_dataurl: true, disable_file_browser: true, allow_web_link: false,
            allow_take_photo: false,
            restrictions: {allowed_file_types: ["image/png", "image/jpeg", "image/webp", "application/pdf"]},
            on_success: file => {
                if (this.draft?.id === id && this.draft.revision === revision) {
                    return this.run(async () => {
                        const form = new FormData();
                        form.set("file", file.file_obj);
                        form.set("plan", id);
                        form.set("revision", String(revision));
                        form.set("page", String(page));
                        this.draft = await call("maps.upload", form, "POST");
                        this.pollBackground();
                    });
                }
            },
        });
    }

    pollBackground() {
        clearTimeout(this.timer);
        const plan = this.draft.id;
        this.timer = window.setTimeout(async () => {
            if (this.draft?.id !== plan) return;
            if (this.busy) {
                this.pollBackground();
                return;
            }
            await this.run(async () => this.resetPlan(await call("maps.get_editor", {plan})));
        }, 900);
    }

    async save() {
        this.draft = await post("maps.save_draft", {plan: this.draft.id, revision: this.draft.revision,
            objects: this.objects, layers: this.layers});
    }

    savePlan() {
        return this.run(async () => {
            await this.save();
            await this.refreshVersions();
        }, __("Draft saved."));
    }

    publishPlan(restore) {
        return this.run(async () => {
            if (!restore) await this.save();
            const plan = this.draft.id;
            await post("maps.publish", {plan, revision: this.draft.revision, restore: Number(restore)});
            this.resetPlan(await call("maps.get_editor", {plan}));
            await this.refreshVersions();
        }, __("Plan published."));
    }

    addLayer() {
        frappe.prompt({fieldname: "label", label: __("Layer name"), fieldtype: "Data", reqd: 1, length: 140},
            ({label}) => {
                this.layers.push({id: requestId(), label, visible: true});
                this.render();
            }, __("Add layer"), __("Add layer"));
    }

    remember() {
        this.undo = [...this.undo.slice(-39), clone(this.objects)];
        this.redo = [];
    }

    historyStep(forward) {
        const from = forward ? this.redo : this.undo;
        const to = forward ? this.undo : this.redo;
        const previous = from.pop();
        if (!previous) return;
        to.push(clone(this.objects));
        this.objects = previous;
        this.render();
    }

    number(value) {
        const step = Math.max(1, this.gridSpacing.get_value() || 1);
        return this.snap.get_value() ? Math.round(value / step) * step : Math.round(value * 10) / 10;
    }

    fresh(shape, x, y) {
        return {object_key: requestId(), resource: null, zone: null, shape, x, y,
            width: Math.min(58, this.draft.width / 4), height: Math.min(36, this.draft.height / 4),
            rotation: 0, points: [], label: "", layer_key: null};
    }

    closePolygon() {
        if (this.polygon.length < 3) return;
        this.remember();
        const [x, y] = this.polygon[0];
        const item = this.fresh("polygon", x, y);
        item.points = this.polygon;
        this.polygon = [];
        this.objects.push(item);
        this.selectedId = item.object_key;
        this.tool = "pointer";
        this.render();
    }

    zoomBy(factor) {
        this.zoom = Math.min(4, Math.max(1, this.zoom * factor));
        this.render();
    }

    duplicate() {
        if (!this.selected) return;
        this.remember();
        const item = clone(this.selected);
        Object.assign(item, {object_key: requestId(), resource: null, x: item.x + 8, y: item.y + 8,
            points: item.points.map(([x, y]) => [x + 8, y + 8])});
        this.objects.push(item);
        this.selectedId = item.object_key;
        this.render();
    }

    batchShapes(entries, columns) {
        if (!entries.length) {
            this.status.text(__("All matching resources are already on the plan.")).show();
            return;
        }
        this.remember();
        const positions = gridPositions(entries.length, Math.max(1, Math.min(50, columns || 5)),
            this.draft.width, this.draft.height);
        for (const [index, entry] of entries.entries()) {
            const geometry = positions[index];
            const shape = this.fresh("rectangle", geometry.x, geometry.y);
            Object.assign(shape, geometry, {resource: entry.id, label: entry.label});
            this.objects.push(shape);
        }
        this.render();
    }

    typeField(required) {
        return {fieldname: "resource_type", label: __("Resource Type"), fieldtype: "Link",
            options: "DN Resource Type", only_select: 1, ignore_link_validation: 1, reqd: Number(required),
            get_query: () => ({query: choices + "map_resource_types", filters: {location: this.location.get_value()}})};
    }

    placeResources() {
        frappe.prompt([this.typeField(false),
            {fieldname: "columns", label: __("Columns"), fieldtype: "Int", non_negative: 1, default: 5, reqd: 1}],
        ({resource_type, columns}) => {
            const placed = new Set(this.objects.map(shape => shape.resource));
            this.batchShapes(this.resources.filter(resource =>
                !placed.has(resource.id) && (!resource_type || resource.type === resource_type)).slice(0, 250), columns);
        }, __("Place existing resources"), __("Place in a grid"));
    }

    createResources() {
        frappe.prompt([this.typeField(true),
            {fieldname: "prefix", label: __("Code prefix"), fieldtype: "Data", reqd: 1, length: 40},
            {fieldname: "count", label: __("Quantity"), fieldtype: "Int", default: 10, non_negative: 1, reqd: 1},
            {fieldname: "columns", label: __("Columns"), fieldtype: "Int", default: 5, non_negative: 1, reqd: 1}],
        values => this.run(async () => {
            const items = Array.from({length: Math.max(1, Math.min(250, values.count))},
                (_, index) => ({code: values.prefix + "-" + String(index + 1).padStart(2, "0")}));
            const location = this.location.get_value();
            const made = await post("resources.bulk_create", {location, resource_type: values.resource_type,
                items, request_id: requestId()});
            const result = await call("resources.search", {location});
            this.resources = result.resources.filter(resource => resource.capabilities.includes("Map"));
            this.batchShapes(made.map(resource => ({id: resource.name, label: resource.label})), values.columns);
        }), __("Create and place resources"), __("Create and place"));
    }

    updateControls() {
        const hasPlan = Boolean(this.draft);
        const pending = this.draft?.processing_state === "Pending";
        const usable = hasPlan && !this.readonly && !pending;
        const hasCanvas = Boolean(this.draft?.width);
        this.layout.toggle(hasPlan).toggleClass("dn-plan-readonly", !usable)
            .toggleClass("dn-plan-empty", !hasCanvas);
        this.sidebar.toggle(usable);
        this.viewport.toggle(hasCanvas);
        this.inspector.toggle(hasCanvas);
        this.location.$input.prop("disabled", this.busy);
        this.version.$input.prop("disabled", this.busy || !this.location.get_value());
        this.fileControls.toggle(usable).find("input,button").prop("disabled", this.busy);
        this.drawing.toggle(usable && hasCanvas).find("button").prop("disabled", this.busy);
        this.canvasActions.toggle(hasCanvas);
        this.batchCommands.toggle(usable && hasCanvas).find("button").prop("disabled", this.busy);
        this.create.closest(".frappe-control").toggle(Boolean(this.draft?.can_create_resources));
        this.finish.toggle(this.tool === "polygon").prop("disabled", this.busy || this.polygon.length < 3);
        this.undoButton.prop("disabled", this.busy || !this.undo.length);
        this.redoButton.prop("disabled", this.busy || !this.redo.length);
        for (const [id, element] of this.toolButtons) element.attr("aria-pressed", id === this.tool);
        this.zoomButton.text(Math.round(this.zoom * 100) + "%");

        const canSelect = hasCanvas && !this.preview.get_value();
        this.emptySelection.toggle(canSelect && !this.selected);
        this.selection.toggle(canSelect && Boolean(this.selected));
        this.position.toggle(Boolean(this.selected && this.selected.shape !== "polygon"));
        this.shapeCommands.toggle(usable).find("button").prop("disabled", this.busy);
        for (const field of this.shapeFields) {
            field.$input.prop("disabled", !this.selected || this.readonly || this.busy);
        }

        const processing = this.draft?.processing_state;
        if (processing === "Pending" || processing === "Failed") {
            this.status.text(processing === "Pending" ? __("Preparing the background…") :
                __("The background could not be processed.")).show();
        }
        this.updateActions();
    }

    updateActions() {
        const hasLocation = Boolean(this.location.get_value());
        const edit = this.draft?.status === "Draft";
        const restore = this.draft?.status === "Archived";
        const signature = [hasLocation, edit, restore, this.draft?.can_publish].join(":");
        if (signature !== this.actionSignature) {
            this.page.clear_actions();
            this.page.clear_inner_toolbar();
            this.page.clear_menu();
            this.newButton = hasLocation && this.page.add_inner_button(__("New draft"), () => this.newPlan())
                .attr("data-cy", "editor-new");
            this.saveButton = edit && this.page.add_inner_button(__("Save draft"), () => this.savePlan())
                .attr("data-cy", "editor-save");
            this.publishButton = this.draft?.can_publish && (edit || restore) && this.page.set_primary_action(
                restore ? __("Restore version") : __("Publish"), () => this.publishPlan(restore), "tick"
            ).attr("data-cy", "editor-publish");
            this.actionSignature = signature;
        }
        this.newButton && this.newButton.prop("disabled", Boolean(this.busy));
        this.saveButton && this.saveButton.prop("disabled", this.busy || this.draft?.processing_state === "Pending");
        this.publishButton && this.publishButton.prop("disabled", this.busy || this.draft?.processing_state !== "Ready");
    }

    render() {
        const layerOptions = [{value: "", label: __("Default layer")}, ...this.layers.map(layer =>
            ({value: layer.id, label: escape(layer.label)}))];
        for (const field of this.shapeFields) {
            if (field.df.fieldname === "layer_key") field.df.options = layerOptions;
            field.set_input(this.selected?.[field.df.fieldname] ?? "");
        }
        this.layerChecklist.df.options = this.layers.map((layer, index) => ({
            value: String(index), label: escape(layer.label), checked: layer.visible,
        }));
        this.layerChecklist.set_options();
        this.updateControls();
        this.draw();
    }

    draw() {
        this.stage?.destroy();
        if (!this.canvas.clientWidth || !this.draft?.width) return;
        const width=this.canvas.clientWidth;
        const smallScale=Math.min(1,width/this.draft.width);
        const stage = this.stage = new Konva.Stage({container:this.canvas,width,height:Math.max(260,this.draft.height*smallScale),
            scaleX:smallScale*this.zoom,scaleY:smallScale*this.zoom,draggable:this.tool==="pan"});
        const layer=new Konva.Layer();
        if(this.image)layer.add(new Konva.Image({image:this.image,width:this.draft.width,height:this.draft.height,listening:false}));
        let focused;
        for(const r of this.objects){
            if(this.layers.some(l=>l.id===r.layer_key&&!l.visible))continue;
            const move=!this.readonly&&!this.busy&&!this.preview.get_value()&&this.tool==="pointer";
            const attrs={x:r.x,y:r.y,rotation:r.rotation,fill:"rgba(30,125,110,0.34)",stroke:"#116757",strokeWidth:1.8,draggable:move};
            let object;
            if(r.shape==="rectangle")object=new Konva.Rect({...attrs,width:r.width,height:r.height,offsetX:r.width/2,offsetY:r.height/2});
            else if(r.shape==="polygon")object=new Konva.Line({...attrs,x:0,y:0,rotation:0,points:r.points.flat(),closed:true});
            else if(r.shape==="marker")object=new Konva.Circle({...attrs,radius:12});
            else object=new Konva.Text({...attrs,text:r.label,strokeWidth:0,fill:this.preview.get_value()?"#143e36":"#126f60",fontSize:16});
            if(r.object_key===this.selectedId)focused=object;
            object.on("click tap",(event)=>{event.cancelBubble=true;if(!this.busy && this.tool==="pointer"&&!this.preview.get_value()){this.selectedId=r.object_key;this.render();}});
            object.on("dragend",()=>{
                this.remember();
                if(r.shape==="polygon"){const dx=this.number(object.x()),dy=this.number(object.y());r.points=r.points.map(([x,y])=>[x+dx,y+dy]);}
                else {r.x=this.number(object.x());r.y=this.number(object.y());}
                this.selectedId=r.object_key;this.render();
            });
            layer.add(object);
            if(r.label&&r.shape!=="text")layer.add(new Konva.Text({x:r.x-45,y:r.y-6,width:90,align:"center",text:r.label,
                fill:"#143e36",fontSize:11,listening:false}));
        }
        if(this.polygon.length)layer.add(new Konva.Line({points:this.polygon.flat(),stroke:"#116757",strokeWidth:2,listening:false}));
        if(focused instanceof Konva.Rect && !this.readonly && !this.busy && !this.preview.get_value()){
            const tr=new Konva.Transformer({nodes:[focused],flipEnabled:false,anchorSize:7});
            tr.on("transformend",()=>{
                if(!this.selected||!focused)return;
                this.remember();const rect=focused;
                this.selected.width=this.number(rect.width()*rect.scaleX());this.selected.height=this.number(rect.height()*rect.scaleY());
                this.selected.rotation=this.number(rect.rotation());this.selected.x=this.number(rect.x());this.selected.y=this.number(rect.y());this.render();
            });layer.add(tr);
        }
        stage.on("click tap",(event)=>{
            if(this.readonly || this.busy||this.preview.get_value()||event.target!==stage||!stage)return;
            if(this.tool==="pointer"){this.selectedId="";this.render();return;}
            if(this.tool==="pan")return;
            const pos=stage.getRelativePointerPosition();if(!pos)return;
            const x=this.number(pos.x),y=this.number(pos.y);
            if(this.tool==="polygon"){this.polygon.push([x,y]);this.render();return;}
            this.remember();const o=this.fresh(this.tool,x,y);this.objects.push(o);this.selectedId=o.object_key;this.tool="pointer";this.render();
        });
        stage.add(layer);
    }
}

window.dinextBookingEditor = async page => {
    if (page.bookingPlanEditor || page.bookingPlanEditorLoading) return;
    page.bookingPlanEditorLoading = true;
    try {
        await loadMessages().catch(() => {});
        page.bookingPlanEditor = new BookingPlanEditor(page);
    } finally {
        page.bookingPlanEditorLoading = false;
    }
};
