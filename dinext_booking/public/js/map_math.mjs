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

// Keep short numbers legible when there is only room for initials on the plan.
export function mapLabel(label, width) {
    if (width >= 76) return label;
    // In dense plans keep the distinguishing number, with no leading padding.
    const digits = label.match(/(\d+)$/u)?.[1];
    const short = label.trim().split(/\s+/u).map(word =>
        /\d/u.test(word) || word.length <= 3 ? word : word[0].toUpperCase()
    ).join(" ");
    if (width >= 48) return short;
    const limit = Math.max(2, Math.floor(width / 7));
    if (digits && (width < 30 || digits.length > 2 || short.length > limit)) {
        return digits.replace(/^0+(?=\d)/, "").slice(-limit);
    }
    return short.length > limit ? short.replace(/\s/g, "").slice(0,limit) : short;
}
