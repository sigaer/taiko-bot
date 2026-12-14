-- Ordered, published V2 export. Use the original ordinal to detect gaps or truncation.
CREATE VIEW catalog.v2_chart WITH (security_invoker=true) AS
 SELECT run_id,ordinal,(attributes->>0)::integer AS song_id,attributes->>1 AS title,
        attributes->>2 AS difficulty,(attributes->>3)::integer AS total_notes,
        (attributes->>4)::float8 AS sub_constant_1,(attributes->>5)::float8 AS main_constant,
        (attributes->>6)::float8 AS sub_constant_2,(attributes->>7)::float8 AS stamina,
        (attributes->>8)::float8 AS handspeed,(attributes->>9)::float8 AS burst,
        (attributes->>10)::float8 AS complex,(attributes->>11)::float8 AS rhythm
 FROM catalog.item WHERE name='constants_id_v2.csv' AND ordinal>0 AND jsonb_array_length(attributes)=12;
GRANT SELECT ON catalog.v2_chart TO da2_catalog_app;
