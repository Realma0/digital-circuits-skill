// Check a native Digital SVG using Chromium's rendered geometry.
const fs = require('node:fs');

function inspectDrawing({ sheet, elements }) {
    const svg = document.querySelector('svg');
    const view = svg.viewBox.baseVal;
    if (!view.width || !view.height) throw new Error('Expected a native SVG viewBox.');
    const layer = svg.querySelector(':scope > g');
    if (!layer) throw new Error('Expected the Digital drawing layer.');
    const origin = svg.getScreenCTM().inverse();
    const localMatrix = node => origin.multiply(node.getScreenCTM());
    const point = (node, x, y) => new DOMPoint(x, y).matrixTransform(localMatrix(node));
    function bounds(node, {x, y, width, height} = node.getBBox()) {
        const corners = [[x,y], [x+width,y], [x,y+height], [x+width,y+height]].map(p => point(node, ...p));
        return [Math.min(...corners.map(p => p.x)), Math.min(...corners.map(p => p.y)),
                Math.max(...corners.map(p => p.x)), Math.max(...corners.map(p => p.y))];
    }
    const pins = [];
    elements.forEach((e, i) => {
        for (const pin of e.pins) {
            pins.push({owner: e.label || e.kind + '#' + i, kind: e.kind, pin: pin.name, pos: pin.pos});
        }
    });
    function componentPin(group) {
        for (const dot of group.querySelectorAll('circle[r="2.0"]')) {
            const p = point(dot, dot.cx.baseVal.value, dot.cy.baseVal.value);
            const pin = pins.find(k => Math.hypot(k.pos[0]-p.x, k.pos[1]-p.y) < 0.5);
            if (pin) return pin;
        }
    }
    function owner(node) {
        const group = node.closest('g');
        const pin = componentPin(group);
        if (pin) return pin.owner;
        return group.querySelector('text')?.textContent || 'symbol';
    }
    function intersects(a, b) {
        return a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
    }
    function inside(point, [left, top, right, bottom], margin) {
        return point.x > left+margin && point.x < right-margin
            && point.y > top+margin && point.y < bottom-margin;
    }
    function characters(label) {
        // Digital uses character spans for subscripts. Spaces between words remain usable gaps.
        label.characters ??= Array.from({length: label.node.getNumberOfChars()}, (_, index) =>
            /\s/.test(label.label[index] || '') ? null : bounds(label.node, label.node.getExtentOfChar(index)))
            .filter(Boolean);
        return label.characters;
    }
    const issues = [];
    const texts = [...layer.querySelectorAll('text')].filter(n => n.textContent.trim());
    const portDisplays = new Map();
    const labels = [];
    for (const node of texts) {
        const box = bounds(node);
        const [x1,y1,x2,y2] = box;
        const label = node.textContent;
        const group = node.closest('g');
        const pin = componentPin(group);
        const component = pin?.owner || group.querySelector('text')?.textContent || 'symbol';
        const note = group !== layer && [...group.children].every(child => child.localName === 'text');
        labels.push({node, label, component, box, group, note});
        if (x1 < view.x-0.5 || y1 < view.y-0.5 || x2 > view.x+view.width+0.5 || y2 > view.y+view.height+0.5)
            issues.push({kind: 'clipped-label', component, label, at: [x1,y1], bounds: box});
        for (const pin of pins) {
            const [x,y] = pin.pos;
            if (x > x1+1 && x < x2-1 && y > y1+1 && y < y2-1)
                issues.push({kind: 'label-over-pin', component, label, pin: pin.owner+'.'+pin.pin, at: [x,y]});
        }
        if (['In', 'Out', 'Clock'].includes(pin?.kind) && group.querySelector('text') === node) {
            // Digital emits the same styled spans for labels that collapse to the same text and subscripts.
            const display = JSON.stringify([node.getAttribute('style'), node.innerHTML]);
            const earlier = portDisplays.get(display);
            if (earlier && earlier.component !== component) {
                issues.push({kind: 'ambiguous-port-label', component, label,
                             ports: [earlier.component, component], at: [x1,y1], otherAt: earlier.at});
            } else if (!earlier) {
                portDisplays.set(display, {component, at: [x1,y1]});
            }
        }
    }
    for (const [index, a] of labels.entries()) {
        if (!a.note) continue;
        for (const [other, b] of labels.entries()) {
            if ((b.note && other >= index) || a.group === b.group || !intersects(a.box, b.box)) continue;
            // Require substantial contact in both axes so adjacent lines and touching edges pass.
            const contact = characters(a).find(left => characters(b).some(right =>
                Math.min(left[2], right[2]) - Math.max(left[0], right[0]) > 2 &&
                Math.min(left[3], right[3]) - Math.max(left[1], right[1]) >
                    Math.min(left[3] - left[1], right[3] - right[1]) / 4));
            if (contact) issues.push({kind: 'overlapping-annotation', component: a.component, label: a.label,
                otherComponent: b.component, otherLabel: b.label, at: contact.slice(0, 2)});
        }
    }
    const bodies = [];
    for (const shape of layer.querySelectorAll('g path, g circle, g rect, g polygon, g ellipse')) {
        if (shape.parentElement === layer || shape.getAttribute('stroke') !== '#000000') continue;
        if (shape.tagName === 'path' && !/[zZ]/.test(shape.getAttribute('d'))) continue;
        const box = bounds(shape);
        if (box[2]-box[0] < 10 || box[3]-box[1] < 10) continue;
        bodies.push({shape, box, name: owner(shape), inverse: localMatrix(shape).inverse()});
    }
    const wires = [...layer.querySelectorAll(':scope > path')].filter(n => n.getAttribute('fill') === 'none');
    for (const [wire, path] of wires.entries()) {
        const box = bounds(path);
        const possible = bodies.filter(body => intersects(box, body.box));
        const nearbyLabels = labels.filter(label => intersects(box, label.box));
        if (!possible.length && !nearbyLabels.length) continue;
        const seen = new Set();
        const reportedLabels = new Set();
        const lastContact = new Map();
        for (let d = 0, length = path.getTotalLength(); d <= length; d += 2) {
            const sample = path.getPointAtLength(d);
            const p = point(path, sample.x, sample.y);
            for (const body of possible) {
                if (seen.has(body.name) || !inside(p, body.box, 2)) continue;
                if (!body.shape.isPointInFill(p.matrixTransform(body.inverse))) continue;
                if (pins.some(k => k.owner === body.name && Math.hypot(k.pos[0]-p.x,k.pos[1]-p.y) <= 6)) continue;
                seen.add(body.name);
                issues.push({kind: 'wire-through-symbol', component: body.name, wire, at: [p.x,p.y]});
            }
            for (const label of nearbyLabels) {
                if (reportedLabels.has(label) || !inside(p, label.box, 1)
                    || !characters(label).some(box => inside(p, box, 1))) continue;
                if (lastContact.get(label) === d-2) {
                    reportedLabels.add(label);
                    issues.push({kind: 'wire-through-label', component: label.component,
                                 label: label.label, wire, at: [p.x,p.y]});
                }
                lastContact.set(label, d);
            }
        }
    }
    return {sheet, viewBox: [view.x,view.y,view.width,view.height], labels: texts.length, wires: wires.length,
            checkedContours: bodies.length, issues};
}

async function main() {
    const {chromium} = require('playwright');
    const [drawing, metadata, output] = process.argv.slice(2);
    const browser = await chromium.launch({headless: true, channel: process.env.DIGITAL_BROWSER_CHANNEL || undefined});
    try {
        const page = await browser.newPage({offline: true});
        await page.route('**/*', route => route.abort());
        // Only Digital's freshly exported drawing is passed here. Embed SVG as an image document without active content.
        const svg = fs.readFileSync(drawing, 'utf8');
        await page.evaluate(source => {
            const root = new DOMParser().parseFromString(source, 'image/svg+xml').documentElement;
            if (root.localName !== 'svg' || root.querySelector('script,foreignObject,image,use'))
                throw new Error('Expected a self-contained native Digital drawing.');
            document.body.replaceChildren(document.importNode(root, true));
        }, svg);
        await page.evaluate(() => document.fonts.ready);
        const report = await page.evaluate(inspectDrawing, JSON.parse(fs.readFileSync(metadata, 'utf8')));
        fs.writeFileSync(output, JSON.stringify(report, null, 2) + '\n', {flag: 'wx'});
        console.log(report.sheet + ': ' + report.issues.length + ' SVG issue(s).');
        if (report.issues.length) process.exitCode = 1;
    } finally {
        await browser.close();
    }
}
main().catch(error => {console.error(error.message); process.exitCode = 1;});
