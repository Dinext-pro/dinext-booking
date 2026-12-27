import {test} from "node:test";
import assert from "node:assert/strict";
import {gridPositions, mapLabel, selectedResource} from "../../dinext_booking/public/js/map_math.mjs";

test("MAP-06 places 30 separate objects within the imported dimensions", () => {
    const inserted=gridPositions(30,5,800,480);
    assert.equal(inserted.length,30);
    assert.equal(new Set(inserted.map(({x,y})=>x+":"+y)).size,30);
    for(const {x,y,width,height} of inserted) {
        assert.ok(x-width/2>=0 && x+width/2<=800);
        assert.ok(y-height/2>=0 && y+height/2<=480);
    }
});
test("AT-20 uses the linked id across geometry revisions",()=>{
    assert.equal(selectedResource([{resource:"A",x:30},{resource:"B",x:96}],"A").x,30);
    assert.equal(selectedResource([{resource:"A",x:60}],"A").x,60);
    assert.equal(selectedResource([{resource:"B",x:90}],"A"),undefined);
});

test("Small map labels retain resource numbers and expand on zoom", () => {
    assert.equal(mapLabel("A-00054", 22), "54");
    assert.equal(mapLabel("Стол 01", 35), "С 01");
    assert.equal(mapLabel("Переговорная Север", 38), "П С");
    assert.equal(mapLabel("Equipment 1000123456", 34), "3456");
    assert.equal(mapLabel("Meeting Room A West Wing", 33), "MRAW");
    assert.equal(mapLabel("Room B12", 42), "R B12");
    assert.equal(mapLabel("Переговорная Север", 98), "Переговорная Север");
});
