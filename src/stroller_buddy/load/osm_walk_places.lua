-- osm2pgsql flex style: what Stroller Buddy keeps from an OSM extract.
--
-- Three raw tables, all EPSG:4326, tags kept whole as jsonb (filtering happens in dbt):
--   osm_ways    highway ways a pedestrian might use, with their node id list
--   osm_nodes   tagged nodes that matter for strollers (kerbs, crossings, lifts, entrances)
--   osm_places  cafés, toilets, libraries, parks, playgrounds (points and areas)
--
-- The area is limited by a bounding box from SB_OSM_BBOX ("minlon,minlat,maxlon,maxlat").
-- A way is kept whole if its own bbox touches the area, so its geometry and its node
-- list always match (osm2pgsql's own --bbox could cut ways at the border).

local function parse_bbox(text)
    local v = {}
    for n in string.gmatch(text or '', '[^,]+') do v[#v + 1] = tonumber(n) end
    if #v ~= 4 then error('SB_OSM_BBOX must be "minlon,minlat,maxlon,maxlat", got: ' .. tostring(text)) end
    return v
end

local AREA = parse_bbox(os.getenv('SB_OSM_BBOX'))

local function touches_area(object)
    local minlon, minlat, maxlon, maxlat = object:get_bbox()
    if minlon == nil then return false end
    return maxlon >= AREA[1] and minlon <= AREA[3] and maxlat >= AREA[2] and minlat <= AREA[4]
end

local function set(list)
    local s = {}
    for _, v in ipairs(list) do s[v] = true end
    return s
end

-- Never walkable: everything else with a highway tag is kept and decided in dbt
local HIGHWAY_DROP = set({ 'motorway', 'motorway_link', 'construction', 'proposed',
                           'abandoned', 'razed', 'raceway', 'bus_guideway', 'platform' })
local NODE_KEYS = { 'barrier', 'kerb', 'crossing', 'entrance', 'tactile_paving' }
local NODE_HIGHWAY = set({ 'crossing', 'elevator', 'traffic_signals' })
local PLACE_AMENITY = set({ 'cafe', 'toilets', 'library' })
local PLACE_LEISURE = set({ 'park', 'playground', 'garden' })

local tables = {}

tables.ways = osm2pgsql.define_way_table('osm_ways', {
    { column = 'tags', type = 'jsonb', not_null = true },
    { column = 'nodes', sql_type = 'bigint[]', not_null = true },
    { column = 'geom', type = 'linestring', projection = 4326, not_null = true },
})

tables.nodes = osm2pgsql.define_node_table('osm_nodes', {
    { column = 'tags', type = 'jsonb', not_null = true },
    { column = 'geom', type = 'point', projection = 4326, not_null = true },
})

tables.places = osm2pgsql.define_table({
    name = 'osm_places',
    ids = { type = 'any', type_column = 'osm_type', id_column = 'osm_id' },
    columns = {
        { column = 'kind', type = 'text', not_null = true },
        { column = 'tags', type = 'jsonb', not_null = true },
        { column = 'geom', type = 'geometry', projection = 4326, not_null = true },
    },
})

local function place_kind(tags)
    if PLACE_AMENITY[tags.amenity] then return tags.amenity end
    if PLACE_LEISURE[tags.leisure] then return tags.leisure end
    return nil
end

function osm2pgsql.process_node(object)
    if not touches_area(object) then return end
    local tags = object.tags

    local kind = place_kind(tags)
    if kind then
        tables.places:insert({ kind = kind, tags = tags, geom = object:as_point() })
    end

    local keep = NODE_HIGHWAY[tags.highway]
    for _, key in ipairs(NODE_KEYS) do
        if tags[key] then keep = true end
    end
    if keep then
        tables.nodes:insert({ tags = tags, geom = object:as_point() })
    end
end

function osm2pgsql.process_way(object)
    if not touches_area(object) then return end
    local tags = object.tags

    if tags.highway and not HIGHWAY_DROP[tags.highway] then
        tables.ways:insert({
            tags = tags,
            nodes = '{' .. table.concat(object.nodes, ',') .. '}',
            geom = object:as_linestring(),
        })
    end

    local kind = place_kind(tags)
    if kind and object.is_closed then
        tables.places:insert({ kind = kind, tags = tags, geom = object:as_polygon() })
    end
end

function osm2pgsql.process_relation(object)
    local tags = object.tags
    local kind = place_kind(tags)
    if kind and tags.type == 'multipolygon' then
        local geom = object:as_multipolygon()
        -- relations have no get_bbox(): test the area's bbox on the built geometry
        local minlon, minlat, maxlon, maxlat = geom:get_bbox()
        if minlon and maxlon >= AREA[1] and minlon <= AREA[3]
            and maxlat >= AREA[2] and minlat <= AREA[4] then
            tables.places:insert({ kind = kind, tags = tags, geom = geom })
        end
    end
end
