// Cielo de Asciifly: por cada píxel, la letra de su celda del mapa (nube, estrella, suelo,
// lluvia o rayo) y su color. cielo.py antepone las constantes compartidas con Python
// (colores, tamaños del atlas de letras, CELL) y le pasa la vista en el uniform `u`.

struct U { ox: i32, oy: i32, fx: f32, fy: f32, cw: f32, ch: f32, zoom: f32, cover: f32,
           m: f32, map_rows: f32, octaves: i32, time: f32 };
@group(0) @binding(0) var<uniform> u: U;
@group(0) @binding(1) var table: texture_2d<f32>;  // 257x257 valores del ruido
@group(0) @binding(2) var atlas: texture_2d<f32>;  // las letras, una al lado de la otra

const STORM_SCALE: f32 = 0.08;  // zonas de tormenta de ~4 pantallas

@vertex fn vs(@builtin(vertex_index) i: u32) -> @builtin(position) vec4<f32> {
    let p = vec2<f32>(f32((i << 1u) & 2u), f32(i & 2u));  // un triángulo que cubre todo
    return vec4<f32>(p * 2.0 - 1.0, 0.0, 1.0);
}

fn T(ix: i32, iy: i32) -> f32 { return textureLoad(table, vec2<i32>(iy, ix), 0).r; }
fn smooth5(t: f32) -> f32 { return t * t * t * (t * (t * 6.0 - 15.0) + 10.0); }

fn noise(x: f32, y: f32) -> f32 {
    let fx = floor(x); let fy = floor(y);
    let su = smooth5(x - fx); let sv = smooth5(y - fy);
    let ix = i32(fx) & 255; let iy = i32(fy) & 255;
    let a = T(ix, iy); let b = T(ix + 1, iy); let c = T(ix, iy + 1); let d = T(ix + 1, iy + 1);
    let top = a + (b - a) * su; let bot = c + (d - c) * su;
    return top + (bot - top) * sv;
}

fn fbm(x: f32, y: f32, oct: i32) -> f32 {
    var total = 0.0; var amp = 1.0; var freq = 1.0; var norm = 0.0;
    for (var k = 0; k < oct; k++) {
        total += noise(x * freq, y * freq) * amp; norm += amp; amp *= 0.5; freq *= 2.0;
    }
    return total / norm;
}

fn ground_top(col: i32) -> f32 {
    let g = fbm(f32(col) * u.zoom * CELL * 0.25, 913.7, 3);
    return floor(u.map_rows * (1.0 - 0.002 - 0.003 * clamp((g - 0.25) / 0.5, 0.0, 1.0)));
}

fn hash(a: i32, b: i32) -> u32 {
    return ((bitcast<u32>(a) * 73856093u) ^ (bitcast<u32>(b) * 19349663u)) * 2654435761u & 0xFFFFFFu;
}

// coordenadas del ruido de las zonas de tormenta (fijas en el mapa)
fn storm_xy(col: i32, row: i32) -> vec2<f32> {
    return vec2<f32>(f32(col) * u.zoom * CELL, f32(row) * u.zoom * 0.09) * STORM_SCALE + vec2<f32>(500.0, 300.0);
}

// 0 = cielo normal .. 1 = centro de una tormenta
fn storm(col: i32, row: i32) -> f32 {
    let p = storm_xy(col, row);
    return smoothstep(0.6, 0.72, noise(p.x, p.y));
}

// nivel de nube (índice en RAMP) de una letra del mapa
fn cloud(col: i32, row: i32) -> i32 {
    let X = f32(col) * u.zoom * CELL;
    let Y = f32(row) * u.zoom * 0.09;  // las letras son el doble de altas que anchas
    let low = f32(row) / max(1.0, u.map_rows - 1.0);  // 0 arriba .. 1 en el suelo
    // menos nube abajo, y del 10% de altitud al suelo se van difuminando hasta desaparecer
    let fade = (1.0 - low * 0.35) * smoothstep(0.0, 0.1, 1.0 - low);
    // deformación lenta: un ruido grande empuja la nube de a poco
    let wx = noise(X * 0.4 + u.m, Y * 0.4 + 37.0) - 0.5;
    let wy = noise(X * 0.4 + 71.0, Y * 0.4 + u.m) - 0.5;
    var v = fbm(X + wx * 1.2, Y + wy * 1.2, u.octaves);
    let cover = u.cover - 0.2 * storm(col, row);  // en la tormenta, más nube
    v = max(v - cover, 0.0) / (1.0 - cover);
    return i32(min(1.0, v * 2.2 * fade) * f32(N));
}

@fragment fn fs(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
    let cs = vec2<f32>(u.cw, u.ch);
    let gp = vec2<f32>(u.fx, u.fy) + floor(pos.xy);  // píxel desde la esquina de la letra de origen
    let cell = floor(gp / cs);
    let inner = vec2<i32>(gp - cell * cs);
    let col = u.ox + i32(cell.x);
    let row = u.oy + i32(cell.y);
    let k = clamp((f32(u.oy) * u.ch + gp.y) / (u.map_rows * u.ch), 0.0, 1.0);
    let st = storm(col, row);
    let sky = mix(SKY_TOP + (SKY_BOT - SKY_TOP) * k, vec3<f32>(55.0, 65.0, 85.0), st * 0.7);
    // relámpago: cada zona (celda del ruido de tormenta) a veces destella un instante
    let zp = storm_xy(col, row);
    let zone = floor(zp);
    let slot = i32(floor(u.time * 0.8));
    let hz = hash(i32(zone.x) + slot * 7919, i32(zone.y));
    var flash = 0.0;
    if (hz % 3u == 0u) {
        // se apaga hacia el borde de la zona, para que no se vea un corte recto
        let e = min(fract(zp), 1.0 - fract(zp));
        flash = exp(-fract(u.time * 0.8) * 12.0) * smoothstep(0.0, 0.25, min(e.x, e.y));
    }
    var bg = sky;
    var fg = sky;
    var idx = 0;
    let top = ground_top(col);
    if (f32(row) >= top) {
        var g = 0;
        if (f32(row) - top >= 1.0) { g = 1; }
        if (f32(row) - top >= 3.0) { g = 2; }
        var gfg = GROUND_FG;
        var gbg = GROUND_BG;
        idx = NR + i32(NS) + g; fg = gfg[g]; bg = gbg[g];
    } else {
        let lv = cloud(col, row);
        if (lv == 0) {
            // estrellas: fijas en el mapa (hash de la celda), del 80% de altura hacia arriba
            let h = hash(col, row);
            let alt = 1.0 - (f32(row) + 0.5) / u.map_rows;
            if (alt >= 0.8 && f32(h) < (0.01 + 0.04 * min(1.0, (alt - 0.8) / 0.2)) * 16777216.0) {
                idx = NR + i32(h % NS); fg = STAR;
            }
        } else {
            // luz desde arriba: más nube encima que debajo = base de la nube, en sombra
            var above = 0; var below = 0;
            if (f32(row - 1) < top) { above = cloud(col, row - 1); }
            if (f32(row + 1) < top) { below = cloud(col, row + 1); }
            let g = 170.0 + 85.0 * f32(lv) / f32(N);
            let base = vec3<f32>(g, g, min(255.0, g + 8.0));
            let sh = clamp(f32(above - below) / f32(N) * 2.5, 0.0, 0.75);
            fg = base + (SHADOW - base) * sh;
            let dark = 60.0 + 60.0 * f32(lv) / f32(N);  // nube de tormenta: gris plomo
            fg = mix(fg, vec3<f32>(dark, dark, dark + 12.0) * (1.0 - 0.5 * sh), st * 0.85);
            idx = lv;
        }
        // lluvia: gotas "/" que caen y el viento corre a la izquierda; sobre cielo y nube liviana
        let fall = u.time * 60.0;
        let wet = f32(hash(col + i32(floor(fall * 0.25)), row - i32(floor(fall)))) < 0.2 * st * 16777216.0;
        if (wet && lv <= 3 && f32(row) / u.map_rows > 0.2) {
            idx = SLASH; fg = vec3<f32>(150.0, 175.0, 220.0);
        }
        // rayos: algunos bloques de 120x40 letras tienen un zigzag de "\" y "/" mientras destella
        let cb = i32(floor(f32(col) / 120.0));
        let rb = i32(floor(f32(row) / 40.0));
        let hb = hash(cb * 31 + slot * 7919, rb);
        let cx = cb * 120 + 20 + i32(hb % 80u);
        let zz = ((row % 6) + 6) % 6;
        if (hb % 4u == 0u && flash > 0.2 && st > 0.5 && lv < 6 && col == cx + min(zz, 6 - zz)) {
            idx = select(SLASH, SLASH + 1, zz < 3); fg = vec3<f32>(255.0, 255.0, 210.0);
        }
        bg = mix(bg, vec3<f32>(235.0, 240.0, 255.0), flash * st * 0.35);
        fg = mix(fg, vec3<f32>(255.0, 255.0, 255.0), flash * st * 0.35);
    }
    let a = textureLoad(atlas, vec2<i32>(idx * i32(u.cw) + inner.x, inner.y), 0).r;
    return vec4<f32>((bg * (1.0 - a) + fg * a) / 255.0, 1.0);
}
