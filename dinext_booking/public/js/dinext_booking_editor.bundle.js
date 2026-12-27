import {createApp} from "vue";
import MapEditor from "./MapEditor.vue";
import {loadMessages} from "./client";

window.dinextBookingEditor = {
    async mount(element) {
        if (element.dataset.mounted) return;
        element.dataset.mounted="1";
        try {await loadMessages();} catch { /* the editor can show authentication errors itself */ }
        createApp(MapEditor).mount(element);
    }
};
