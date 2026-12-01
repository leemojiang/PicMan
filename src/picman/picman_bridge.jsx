/* Install in Adobe Bridge's Startup Scripts folder. */
(function () {
    if (typeof MenuElement === "undefined" || typeof app === "undefined") return;

    var menu = MenuElement.create("command", "PicMan: Import Stacks", "at the end of Tools", "picmanImportStacks");
    menu.onSelect = importStacks;

    function key(thumbnail) {
        return "$" + thumbnail.spec.fsName;
    }

    function stackFor(doc, thumbnail) {
        var stack = doc.getStackForThumbnail(thumbnail);
        return stack && stack.isValid() ? stack : null;
    }

    function importStacks() {
        var doc = app.document;
        var folder = doc && doc.presentationPath && new Folder(doc.presentationPath);
        if (!folder || !folder.exists) {
            alert("PicMan: Open a filesystem folder in Bridge first.");
            return;
        }
        var base = folder.absoluteURI.replace(/\/$/, "") + "/";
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
                    if (!name || name === "." || name === ".." || /[\\\/\x00-\x1f\x7f]/.test(name)) break;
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
}());

