({approvedOrigin, paths, maxEvents = 200, maxCells = 10000}) => {
    approvedOrigin = new URL(approvedOrigin).origin;
    if (location.origin !== approvedOrigin || window.__apiRegression) return;
    const originals = {
        fetch: window.fetch, decrypt: crypto.subtle.decrypt,
        bufferSlice: ArrayBuffer.prototype.slice,
        slice: Uint8Array.prototype.slice, subarray: Uint8Array.prototype.subarray
    };
    const associations = new WeakMap();
    let active = null;
    let events = [];
    let truncated = false;
    let installed = true;

    function summarize(data) {
        if (!data || !Array.isArray(data.years) || !data.geos ||
            typeof data.geos !== 'object' || Array.isArray(data.geos) ||
            Object.keys(data).some(key => !['years', 'geos'].includes(key))) {
            throw new Error('unsupported_root');
        }
        const years = data.years;
        if (!years.length || years.length > 200 ||
            years.some(year => !Number.isInteger(year) || year < 1900 || year > 2200) ||
            new Set(years).size !== years.length) throw new Error('invalid_years');
        const cells = [];
        const entities = new Set();
        let visited = 0;
        function walk(node, path) {
            if (++visited > maxCells || path.length > 5 || !node ||
                typeof node !== 'object' || Array.isArray(node)) {
                throw new Error('unsupported_or_oversized_shape');
            }
            if (path.length && Object.keys(node).length === 0) entities.add(path.join('/'));
            for (const [key, value] of Object.entries(node)) {
                if (!key.length || key.length > 120 || key.includes('/')) {
                    throw new Error('unsupported_identifier');
                }
                if (['hh', 'fw'].includes(key)) {
                    if (!path.length) throw new Error('missing_entity');
                    entities.add(path.join('/'));
                    let entries;
                    if (Array.isArray(value)) {
                        if (value.length !== years.length) throw new Error('unaligned_measure');
                        entries = years.map((year, index) => [year, value[index]]);
                    } else if (value && typeof value === 'object' &&
                        Object.keys(value).every(year => years.some(y => String(y) === year))) {
                        entries = Object.entries(value).map(([year, v]) => [Number(year), v]);
                    } else {
                        throw new Error('unsupported_measure');
                    }
                    for (const [year, stock] of entries) {
                        if (stock === null) continue;
                        if (typeof stock !== 'number' || !Number.isFinite(stock)) {
                            throw new Error('non_numeric_stock');
                        }
                        if (cells.length >= maxCells) throw new Error('too_many_cells');
                        cells.push([path.join('/'), key, year]);
                    }
                } else {
                    walk(value, [...path, key]);
                }
            }
        }
        walk(data.geos, []);
        return {years, cells, entities: [...entities]};
    }

    function capture(event, data) {
        if (!installed || !active || event.caseId !== active.id) return;
        try {
            event.shape = summarize(data);
            delete event.error;
        } catch (error) {
            event.error = 'unsupported_response_shape';
        }
    }
    function parse(event, text) {
        if (text.length > 2 * 1024 * 1024) {
            event.error = 'response_too_large';
            return;
        }
        try {
            capture(event, JSON.parse(text));
        } catch (error) {
            event.error = 'response_not_json';
        }
    }
    function tag(source, result) {
        const event = associations.get(source) || associations.get(source.buffer);
        if (event) {
            associations.set(result, event);
            if (result.buffer) associations.set(result.buffer, event);
        }
        return result;
    }
    ArrayBuffer.prototype.slice = function(...args) {
        return tag(this, originals.bufferSlice.apply(this, args));
    };
    Uint8Array.prototype.slice = function(...args) {
        return tag(this, originals.slice.apply(this, args));
    };
    Uint8Array.prototype.subarray = function(...args) {
        return tag(this, originals.subarray.apply(this, args));
    };
    window.fetch = async function(...args) {
        const url = new URL(args[0] instanceof Request ? args[0].url : args[0], location.href);
        const caseAtStart = active;
        let event;
        if (installed && caseAtStart && url.origin === approvedOrigin &&
            paths.includes(url.pathname) && url.pathname === caseAtStart.path) {
            if (events.length >= maxEvents) {
                truncated = true;
            } else {
                event = {caseId: caseAtStart.id, path: url.pathname, status: null};
                events.push(event);
            }
        }
        let response;
        try {
            response = await originals.fetch.apply(this, args);
        } catch (error) {
            if (event) event.error = 'request_failed';
            throw error;
        }
        if (!event) return response;
        event.status = response.status;
        const readBuffer = response.arrayBuffer.bind(response);
        const readJson = response.json.bind(response);
        const readText = response.text.bind(response);
        response.arrayBuffer = async () => {
            const buffer = await readBuffer();
            associations.set(buffer, event);
            if ((response.headers.get('content-type') || '').includes('json')) {
                if (buffer.byteLength <= 2 * 1024 * 1024) parse(event, new TextDecoder().decode(buffer));
                else event.error = 'response_too_large';
            }
            return buffer;
        };
        response.json = async () => {
            const data = await readJson();
            capture(event, data);
            return data;
        };
        response.text = async () => {
            const text = await readText();
            parse(event, text);
            return text;
        };
        return response;
    };
    crypto.subtle.decrypt = async function(...args) {
        const result = await originals.decrypt.apply(this, args);
        const event = associations.get(args[2]) || associations.get(args[2].buffer);
        if (event && installed && active && event.caseId === active.id) {
            if (result.byteLength <= 2 * 1024 * 1024) parse(event, new TextDecoder().decode(result));
            else event.error = 'response_too_large';
        }
        return result;
    };
    window.__apiRegression = {
        begin(id, path) {
            if (!paths.includes(path)) throw new Error('Endpoint is not approved');
            active = {id, path};
            events = [];
            truncated = false;
        },
        snapshot() { return {events, truncated}; },
        restore() {
            installed = false;
            active = null;
            window.fetch = originals.fetch;
            crypto.subtle.decrypt = originals.decrypt;
            ArrayBuffer.prototype.slice = originals.bufferSlice;
            Uint8Array.prototype.slice = originals.slice;
            Uint8Array.prototype.subarray = originals.subarray;
            delete window.__apiRegression;
        }
    };
}
