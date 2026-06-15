-- ── Initial material catalog ──────────────────────────────────────────────────
-- This is the starting inventory for the 3D printing business.
-- Prices are in CRC (Costa Rican colón) per gram.
-- ON CONFLICT DO NOTHING makes this script safe to run multiple times
-- (e.g. if docker-entrypoint-initdb.d re-runs on a partially initialized volume).

INSERT INTO materials (nombre, color, acabado, stock_unidades, precio_por_gramo, descripcion, activo)
VALUES
    -- ── PLA ──────────────────────────────────────────────────────────────────
    -- PLA (Polylactic Acid): easiest to print, biodegradable, low warping.
    -- Best for: prototypes, decorative pieces, low-stress parts.
    -- Not suitable for: heat exposure > 60°C, outdoor use, mechanical load.
    ('PLA', 'Blanco',  'liso',  100, 0.0150, 'PLA estándar. Ideal para prototipos, maquetas y piezas decorativas. Fácil de imprimir, baja deformación.', TRUE),
    ('PLA', 'Negro',   'liso',  100, 0.0150, 'PLA estándar. Ideal para prototipos, maquetas y piezas decorativas. Fácil de imprimir, baja deformación.', TRUE),
    ('PLA', 'Rojo',    'liso',   80, 0.0150, 'PLA estándar. Ideal para prototipos, maquetas y piezas decorativas. Fácil de imprimir, baja deformación.', TRUE),
    -- Dorado is priced slightly higher due to metallic pigment cost.
    ('PLA', 'Dorado',  'liso',   50, 0.0180, 'PLA con acabado metálico dorado. Decorativo. No apto para piezas mecánicas.', TRUE),

    -- ── PETG ─────────────────────────────────────────────────────────────────
    -- PETG (Polyethylene Terephthalate Glycol): food-safe, moisture resistant.
    -- Best for: functional parts, water-contact items, moderate heat (< 80°C).
    ('PETG', 'Blanco', 'liso',   80, 0.0200, 'PETG resistente a humedad y temperatura moderada. Apto para piezas funcionales y contenedores de alimentos.', TRUE),
    ('PETG', 'Negro',  'liso',   80, 0.0200, 'PETG resistente a humedad y temperatura moderada. Apto para piezas funcionales y contenedores de alimentos.', TRUE),

    -- ── ABS ──────────────────────────────────────────────────────────────────
    -- ABS (Acrylonitrile Butadiene Styrene): strong and heat-resistant.
    -- Best for: technical/mechanical parts, enclosures, high-temp environments.
    -- Requires: ventilation (fumes), enclosed print bed (warping risk).
    ('ABS',  'Blanco', 'liso',   60, 0.0180, 'ABS alta resistencia mecánica y térmica. Requiere ventilación. Ideal para piezas técnicas.', TRUE),
    ('ABS',  'Negro',  'liso',   60, 0.0180, 'ABS alta resistencia mecánica y térmica. Requiere ventilación. Ideal para piezas técnicas.', TRUE),

    -- ── TPU ──────────────────────────────────────────────────────────────────
    -- TPU (Thermoplastic Polyurethane): flexible and impact-resistant.
    -- Best for: phone cases, gaskets, vibration dampeners, grips.
    -- Higher price reflects its more complex printing process.
    ('TPU',  'Negro',  'liso',   40, 0.0280, 'TPU flexible y resistente al impacto. Ideal para fundas, juntas, piezas con absorción de golpes.', TRUE)

ON CONFLICT DO NOTHING;
