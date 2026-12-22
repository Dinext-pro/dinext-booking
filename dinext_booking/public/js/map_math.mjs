export function gridPositions(count, columns, width, height) {
    const rows = Math.ceil(count / columns);
    const dx = width / (columns + 1);
    const dy = height / (rows + 1);
    return Array.from({length:count}, (_,i)=>({x:dx*((i%columns)+1),y:dy*(Math.floor(i/columns)+1),
        width:dx*0.7,height:dy*0.7}));
}
export function selectedResource(shapes, resource) {
    return shapes.find(shape=>shape.resource===resource);
}
