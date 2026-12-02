#target bridge
/* Keep this startup script ASCII for Bridge's Windows startup loader. */
(function () {
    if (typeof MenuElement === "undefined" || typeof app === "undefined") return;

    var menu = MenuElement.create("command", "PicMan: Import Stacks", "at the end of Tools", "picmanImportStacks");
    menu.onSelect = importStacks;
    var filterMenu = MenuElement.create("command", "PicMan: Apply Filter", "at the end of Tools", "picmanApplyFilter");
    filterMenu.onSelect = applyFilter;

    var XMP_NS = "http://ns.adobe.com/xap/1.0/";
    var DC_NS = "http://purl.org/dc/elements/1.1/";
    var PICMAN_NS = "https://picman.app/ns/filter/1.0/";

    function key(thumbnail) {
        return "$" + thumbnail.spec.fsName;
    }

    function stackFor(doc, thumbnail) {
        var stack = doc.getStackForThumbnail(thumbnail);
        return stack && stack.isValid() ? stack : null;
    }

    function withoutTrailingSlash(path) {
        return path.charAt(path.length - 1) === "/" ? path.slice(0, -1) : path;
    }

    function isPathSegment(name) {
        return name && name !== "." && name !== ".." &&
            name.indexOf("/") === -1 && name.indexOf("\\") === -1 &&
            !/[\x00-\x1f\x7f]/.test(name);
    }

    function importStacks() {
        var doc = app.document;
        var folder = doc && doc.presentationPath && new Folder(doc.presentationPath);
        if (!folder || !folder.exists) {
            alert("PicMan: Open a filesystem folder in Bridge first.");
            return;
        }
        var base = withoutTrailingSlash(folder.absoluteURI) + "/";
        var manifest = new File(base + ".picman-stacks.txt");
        manifest.encoding = "UTF-8";
        if (!manifest.exists || !manifest.open("r")) {
            alert("PicMan: No readable .picman-stacks.txt in the current folder.");
            return;
        }
        var lines;
        try {
            lines = manifest.read().split(/\r\n|\n|\r/);
        } finally {
            manifest.close();
        }
        if (lines.shift() !== "PICMAN_STACKS_V1") {
            alert("PicMan: Unsupported stack manifest header.");
            return;
        }

        var visible = doc.visibleThumbnails, byPath = {};
        var i, j, stack, members;
        for (i = 0; i < visible.length; i++) {
            if (visible[i].spec instanceof File) byPath[key(visible[i])] = visible[i];
        }
        // A collapsed stack may hide its non-top members from visibleThumbnails.
        var existing = doc.stacks;
        for (i = 0; i < existing.length; i++) {
            members = existing[i].thumbnails;
            for (j = 0; j < members.length; j++) byPath[key(members[j])] = members[j];
        }

        var created = 0, unchanged = 0, skipped = 0, failedTop = 0;
        for (i = 0; i < lines.length; i++) {
            if (!lines[i]) continue;
            var encoded = lines[i].split("\t");
            var thumbs = [], requested = {};
            try {
                for (j = 0; j < encoded.length; j++) {
                    var name = decodeURIComponent(encoded[j]);
                    if (!isPathSegment(name)) break;
                    var file = new File(base + encoded[j]);
                    var index = "$" + file.fsName;
                    if (!byPath[index] || requested[index]) break;
                    requested[index] = true;
                    thumbs.push(byPath[index]);
                }
                if (thumbs.length < 2 || thumbs.length !== encoded.length) {
                    skipped++;
                    continue;
                }

                stack = null;
                for (j = 0; j < thumbs.length && !stack; j++) stack = stackFor(doc, thumbs[j]);
                if (stack) {
                    // Preserve existing stacks, including any representative chosen in Bridge.
                    members = stack.thumbnails;
                    var identical = members.length === thumbs.length;
                    for (j = 0; identical && j < members.length; j++) identical = !!requested[key(members[j])];
                    if (identical) unchanged++; else skipped++;
                    continue;
                }

                doc.deselectAll();
                for (j = 0; j < thumbs.length; j++) doc.select(thumbs[j]);
                if (doc.selectionLength !== thumbs.length) {
                    skipped++;
                    continue;
                }
                doc.chooseMenuItem("StackGroup");
                stack = stackFor(doc, thumbs[0]);
                if (!stack || stack.thumbnails.length !== thumbs.length) {
                    skipped++;
                    continue;
                }
                created++;
                if (key(stack.thumbnails[0]) !== key(thumbs[0])) {
                    try {
                        var expanded = stack.isExpanded;
                        if (!expanded) stack.expand();
                        try {
                            doc.deselectAll();
                            doc.select(thumbs[0]);
                            doc.chooseMenuItem("PromoteToTopOfStack");
                            if (key(stackFor(doc, thumbs[0]).thumbnails[0]) !== key(thumbs[0])) failedTop++;
                        } finally {
                            if (!expanded) stackFor(doc, thumbs[0]).collapse();
                        }
                    } catch (promoteError) {
                        failedTop++;
                    }
                }
            } catch (stackError) {
                skipped++;
            }
        }
        doc.deselectAll();
        doc.flushStackProperties();
        alert("PicMan stacks: " + created + " created, " + unchanged + " already present, " +
            skipped + " skipped, " + failedTop + " top thumbnails not set.");
    }

    function normalizePath(path) {
        return withoutTrailingSlash(String(path).split("\\").join("/")).toLowerCase();
    }

    function collectThumbnails(doc) {
        var result = {}, visible = doc.visibleThumbnails, existing = doc.stacks;
        var i, j, members, thumbnail;
        for (i = 0; i < visible.length; i++) {
            thumbnail = visible[i];
            if (thumbnail.spec instanceof File) result[normalizePath(thumbnail.spec.fsName)] = thumbnail;
        }
        // Members of a collapsed stack are not always present in visibleThumbnails.
        for (i = 0; i < existing.length; i++) {
            members = existing[i].thumbnails;
            for (j = 0; j < members.length; j++) {
                thumbnail = members[j];
                if (thumbnail.spec instanceof File) result[normalizePath(thumbnail.spec.fsName)] = thumbnail;
            }
        }
        return result;
    }

    function filterRows(data) {
        if (data.schema !== "picman.filter/v1") throw new Error("Unsupported filter schema; expected picman.filter/v1.");
        var source = data.photos || data.results || data.files;
        var rows = [], name, value, i;
        if (!source) throw new Error("Filter JSON needs a results, photos, or files field.");
        if (data.photos && !(source instanceof Array)) {
            for (name in source) {
                if (Object.prototype.hasOwnProperty.call(source, name) && source[name] && source[name].status === "complete") {
                    value = source[name].result || {};
                    rows.push({ key: name, value: value, relativeKey: true });
                }
            }
        } else if (source instanceof Array) {
            for (i = 0; i < source.length; i++) {
                value = source[i];
                if (value && typeof value === "object") rows.push({ key: value.path || value.relative_path || value.file || value.filename, value: value });
            }
        } else {
            for (name in source) {
                if (source.hasOwnProperty(name) && source[name] && typeof source[name] === "object") {
                    rows.push({ key: name, value: source[name] });
                }
            }
        }
        if (!rows.length) throw new Error("Filter JSON contains no photo results.");
        return rows;
    }

    function hasDrivePrefix(path) {
        var first = path.charCodeAt(0);
        return path.charAt(1) === ":" &&
            ((first >= 65 && first <= 90) || (first >= 97 && first <= 122));
    }

    function resolveRowPath(root, entry) {
        if (entry.relativeKey) {
            // In v1, task-specific result fields cannot override the asset key.
            var key = entry.key, parts = key.split("/"), i;
            if (hasDrivePrefix(key)) return "";
            for (i = 0; i < parts.length; i++) {
                if (!isPathSegment(parts[i])) return "";
            }
            return root + "/" + key;
        }
        var row = entry.value;
        var path = row.path || row.relative_path || row.file || row.filename || entry.key;
        if (!path) return "";
        path = String(path);
        // ExtendScript rejects some regex literals that mix the two separators.
        var separator = path.charAt(2);
        if (path.charAt(0) === "/" || path.indexOf("\\\\") === 0 ||
            (hasDrivePrefix(path) && (separator === "/" || separator === "\\"))) return path;
        return root + "/" + path;
    }

    function rowIsSelected(row, threshold) {
        if (row.select === true || row.status === "select" || row.status === "selected") return true;
        if (row.select === false || row.status === "reject" || row.status === "rejected" || row.status === "unselect") return false;
        return typeof row.score === "number" && row.score >= threshold;
    }

    function writeTags(thumbnail, tags) {
        if (typeof tags === "string") tags = [tags];
        if (!(tags instanceof Array) || !tags.length) return true;
        try {
            if (typeof ExternalObject !== "undefined" && !ExternalObject.AdobeXMPScript) {
                ExternalObject.AdobeXMPScript = new ExternalObject("lib:AdobeXMPScript");
            }
            if (typeof XMPFile === "undefined" || typeof XMPMeta === "undefined") return false;
            var xmpFile = new XMPFile(thumbnail.spec.fsName, XMPConst.FILE_UNKNOWN, XMPConst.OPEN_FOR_UPDATE);
            var xmp = xmpFile.getXMP();
            if (!xmp) xmp = new XMPMeta();
            XMPMeta.registerNamespace(DC_NS, "dc");
            var count = xmp.countArrayItems(DC_NS, "subject"), i, tag, found, j;
            for (i = 0; i < tags.length; i++) {
                tag = String(tags[i]);
                if (!tag) continue;
                found = false;
                for (j = 1; j <= count; j++) {
                    if (xmp.getArrayItem(DC_NS, "subject", j) === tag) { found = true; break; }
                }
                if (!found) {
                    xmp.appendArrayItem(DC_NS, "subject", tag, 0, XMPConst.ARRAY_IS_UNORDERED);
                    count++;
                }
            }
            xmpFile.putXMP(xmp);
            xmpFile.closeFile(XMPConst.CLOSE_UPDATE_SAFELY);
            thumbnail.refresh();
            return true;
        } catch (tagError) {
            try { if (xmpFile) xmpFile.closeFile(XMPConst.CLOSE_DISCARD); } catch (closeError) {}
            return false;
        }
    }

    function applySimpleMetadata(thumbnail, row) {
        var label = row.suggested_label;
        if (label === undefined) label = row.label;
        if (label === undefined) label = row.tag;
        if (label !== undefined) thumbnail.label = String(label);
        var md = thumbnail.synchronousMetadata;
        if (md && row.comment !== undefined) {
            md.namespace = PICMAN_NS;
            md.Comment = String(row.comment);
        }
        return writeTags(thumbnail, row.tags);
    }

    function setRank(thumbnail, rank) {
        var md = thumbnail.synchronousMetadata;
        if (!md) return false;
        md.namespace = PICMAN_NS;
        md.Rank = String(rank);
        return true;
    }

    function parseJson(text) {
        if (typeof JSON !== "undefined" && JSON.parse) return JSON.parse(text);
        var position = 0;
        function whitespace() {
            while (/\s/.test(text.charAt(position)) && position < text.length) position++;
        }
        function stringValue() {
            var value = "";
            position++;
            while (position < text.length) {
                var ch = text.charAt(position++);
                if (ch === '"') return value;
                if (ch === "\\") {
                    ch = text.charAt(position++);
                    if (ch === "u") {
                        var hex = text.substr(position, 4);
                        if (!/^[0-9a-fA-F]{4}$/.test(hex)) throw new Error("Invalid Unicode escape.");
                        value += String.fromCharCode(parseInt(hex, 16));
                        position += 4;
                    } else {
                        var escapes = { '"': '"', "\\": "\\", "/": "/", b: "\b", f: "\f", n: "\n", r: "\r", t: "\t" };
                        if (escapes[ch] === undefined) throw new Error("Invalid string escape.");
                        value += escapes[ch];
                    }
                } else {
                    if (ch < " ") throw new Error("Unescaped control character.");
                    value += ch;
                }
            }
            throw new Error("Unterminated string.");
        }
        function value() {
            whitespace();
            var ch = text.charAt(position), result, key, match;
            if (ch === '"') return stringValue();
            if (ch === "{") {
                position++;
                result = {};
                whitespace();
                if (text.charAt(position) === "}") { position++; return result; }
                while (position < text.length) {
                    whitespace();
                    if (text.charAt(position) !== '"') throw new Error("Expected an object key.");
                    key = stringValue();
                    whitespace();
                    if (text.charAt(position++) !== ":") throw new Error("Expected a colon.");
                    result[key] = value();
                    whitespace();
                    ch = text.charAt(position++);
                    if (ch === "}") return result;
                    if (ch !== ",") throw new Error("Expected a comma or closing brace.");
                }
                throw new Error("Unterminated object.");
            }
            if (ch === "[") {
                position++;
                result = [];
                whitespace();
                if (text.charAt(position) === "]") { position++; return result; }
                while (position < text.length) {
                    result.push(value());
                    whitespace();
                    ch = text.charAt(position++);
                    if (ch === "]") return result;
                    if (ch !== ",") throw new Error("Expected a comma or closing bracket.");
                }
                throw new Error("Unterminated array.");
            }
            if (text.substr(position, 4) === "true") { position += 4; return true; }
            if (text.substr(position, 5) === "false") { position += 5; return false; }
            if (text.substr(position, 4) === "null") { position += 4; return null; }
            match = text.substring(position).match(/^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/);
            if (!match) throw new Error("Invalid JSON value.");
            position += match[0].length;
            return Number(match[0]);
        }
        var parsed = value();
        whitespace();
        if (position !== text.length) throw new Error("Unexpected text after JSON value.");
        return parsed;
    }

    function applyFilter() {
        var doc = app.document;
        var folder = doc && doc.presentationPath && new Folder(doc.presentationPath);
        if (!folder || !folder.exists) {
            alert("PicMan: Open a filesystem folder in Bridge first.");
            return;
        }
        var file = File.openDialog("Choose a PicMan filter JSON", "*.json");
        if (!file) return;
        file.encoding = "UTF-8";
        if (!file.open("r")) { alert("PicMan: Cannot read the filter file."); return; }
        var data;
        try {
            var contents = file.read();
            data = parseJson(contents);
        } catch (parseError) {
            file.close();
            alert("PicMan: Invalid filter JSON. " + parseError.message);
            return;
        }
        file.close();

        var rows;
        try { rows = filterRows(data); }
        catch (rowsError) { alert("PicMan: " + rowsError.message); return; }

        var mode = prompt(
            "Choose apply mode:\nlabel = write suggested labels, tags and comments\nthreshold = write Select/Reject labels from a score threshold\nstars = map score order to 1-5 stars\nrank = write PicMan Rank metadata\nselection = only select matching thumbnails in Bridge\n\nEnter label, threshold, stars, rank, or selection:",
            "label"
        );
        if (!mode) return;
        mode = mode.toLowerCase();
        if (mode !== "label" && mode !== "threshold" && mode !== "stars" && mode !== "rank" && mode !== "selection") {
            alert("PicMan: Unknown mode. Choose label, threshold, stars, rank, or selection.");
            return;
        }
        var threshold = 0, selectedLabel = "Select", unselectedLabel = "";
        var defaults = data.filter && data.filter.apply_defaults;
        var thresholdConfig = defaults && defaults.threshold;
        if (mode === "threshold" || mode === "selection") {
            var thresholdDefault = thresholdConfig && thresholdConfig.value !== undefined ? String(thresholdConfig.value) : "50";
            var thresholdText = prompt("Use this numeric score threshold.", thresholdDefault);
            if (thresholdText === null) return;
            threshold = Number(thresholdText);
            if (isNaN(threshold)) { alert("PicMan: Threshold must be a number."); return; }
        }
        if (mode === "threshold") {
            selectedLabel = String(thresholdConfig && thresholdConfig.selected_label !== undefined ? thresholdConfig.selected_label : "Select");
            unselectedLabel = String(thresholdConfig && thresholdConfig.unselected_label !== undefined ? thresholdConfig.unselected_label : "");
            var selectedLabelInput = prompt("Bridge label at or above the threshold (empty clears the label):", selectedLabel);
            if (selectedLabelInput === null) return;
            selectedLabel = selectedLabelInput;
            var unselectedLabelInput = prompt("Bridge label below the threshold (empty clears the label):", unselectedLabel);
            if (unselectedLabelInput === null) return;
            unselectedLabel = unselectedLabelInput;
        }

        var root = folder.fsName;
        var byPath = collectThumbnails(doc), matched = [], missing = 0, i, row, thumbnail, path;
        for (i = 0; i < rows.length; i++) {
            row = rows[i];
            path = resolveRowPath(root, row);
            if (!path) { missing++; continue; }
            thumbnail = byPath[normalizePath(path)];
            if (!thumbnail) {
                var diskFile = new File(path);
                if (diskFile.exists) thumbnail = new Thumbnail(diskFile);
            }
            if (!thumbnail) { missing++; continue; }
            matched.push({ thumbnail: thumbnail, row: row.value });
        }

        var changed = 0, failures = 0, selected = 0;
        if (mode === "selection") {
            doc.deselectAll();
            for (i = 0; i < matched.length; i++) {
                if (rowIsSelected(matched[i].row, threshold)) {
                    try {
                        doc.select(matched[i].thumbnail);
                        selected++;
                    } catch (selectionError) { failures++; }
                }
            }
            changed = matched.length;
        } else if (mode === "threshold") {
            for (i = 0; i < matched.length; i++) {
                var score = matched[i].row.score;
                if (typeof score !== "number" || !isFinite(score)) continue;
                try {
                    var rowLabel = score >= threshold ? selectedLabel : unselectedLabel;
                    matched[i].thumbnail.label = rowLabel;
                    matched[i].thumbnail.refresh();
                    changed++;
                } catch (thresholdError) { failures++; }
            }
        } else if (mode === "label") {
            for (i = 0; i < matched.length; i++) {
                try {
                    if (applySimpleMetadata(matched[i].thumbnail, matched[i].row)) changed++;
                    else failures++;
                } catch (metadataError) { failures++; }
            }
        } else {
            var scored = [];
            for (i = 0; i < matched.length; i++) {
                if (typeof matched[i].row.score === "number") scored.push(matched[i]);
            }
            scored.sort(function (a, b) { return b.row.score - a.row.score; });
            for (i = 0; i < scored.length; i++) {
                try {
                    var rank = i + 1;
                    if (mode === "stars") {
                        // Higher score receives more stars; equal scores receive the same rating.
                        var first = i;
                        while (first > 0 && scored[first - 1].row.score === scored[i].row.score) first--;
                        var rating = Math.max(1, 5 - Math.floor(5 * first / scored.length));
                        scored[i].thumbnail.rating = rating;
                    } else if (!setRank(scored[i].thumbnail, rank)) {
                        failures++;
                        continue;
                    }
                    changed++;
                } catch (ratingError) { failures++; }
            }
        }
        alert("PicMan filter: " + changed + " applied, " + missing + " missing files, " +
            failures + " failed" + (mode === "selection" ? ", " + selected + " selected" : "") + ".");
    }
}());
