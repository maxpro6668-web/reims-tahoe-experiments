ObjC.import('AppKit');

const application = Application.currentApplication();
application.includeStandardAdditions = true;
const clipboard = $.NSPasteboard.generalPasteboard;
const endpoint = 'http://10.123.77.2:18762/';
const quote = value => "'" + String(value).replace(/'/g, "'\\''") + "'";

function curl(argumentsString) {
    return application.doShellScript('/usr/bin/curl -fsS --noproxy "*" --connect-timeout 2 --max-time 300 ' + argumentsString);
}

function getBase() {
    const url = curl('-L -o /dev/null -w ' + quote('%{url_effective}') + ' ' + quote(endpoint));
    if (!/^http:\/\/10\.123\.77\.2:18762\/[A-Za-z0-9_-]{16}\/$/.test(url)) {
        throw Error('Unexpected clipboard service URL');
    }
    return url + 'native/';
}

function sendCurrent(base) {
    const items = clipboard.pasteboardItems;
    if (items && Number(items.count) === 1) {
        const encodedURL = ObjC.unwrap(items.objectAtIndex(0).stringForType('public.file-url'));
        if (encodedURL) {
            const url = $.NSURL.URLWithString(encodedURL);
            if (!url.isFileURL) return;
            const path = ObjC.unwrap(url.path);
            const name = ObjC.unwrap(url.lastPathComponent);
            const attributes = $.NSFileManager.defaultManager.attributesOfItemAtPathError(path, null);
            if (ObjC.unwrap(attributes.objectForKey($.NSFileType)) !== 'NSFileTypeRegular') return;
            curl('-H ' + quote('X-File-Name: ' + encodeURIComponent(name)) +
                 ' --data-binary ' + quote('@' + path) + ' ' + quote(base + 'upload'));
            return;
        }
    } else if (items && Number(items.count) > 1) {
        return;
    }
    const value = ObjC.unwrap(clipboard.stringForType('public.utf8-plain-text'));
    if (typeof value !== 'string' || value.length > 12000) return;
    curl('-H ' + quote('Content-Type: application/json') + ' --data-binary ' +
         quote(JSON.stringify({text: value})) + ' ' + quote(base + 'windows'));
}

let sequence = Number(clipboard.changeCount);
let seen;
let base;
while (true) {
    try {
        if (!base) {
            base = getBase();
            seen = JSON.parse(curl(quote(base + 'mac'))).id;
        }
        const current = Number(clipboard.changeCount);
        if (current !== sequence) {
            sendCurrent(base);
            sequence = current;
        }
        const incoming = JSON.parse(curl(quote(base + 'mac')));
        if (incoming.id && incoming.id !== seen && Number(clipboard.changeCount) === sequence) {
            clipboard.clearContents;
            if (incoming.text) clipboard.setStringForType(incoming.text, 'public.utf8-plain-text');
            sequence = Number(clipboard.changeCount);
            seen = incoming.id;
        }
    } catch (_) {
        base = undefined;
        delay(1);
    }
    delay(0.4);
}
