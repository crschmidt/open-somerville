[out:json][timeout:240][maxsize:536870912];
rel["boundary"="administrative"]["admin_level"="8"]["name"="Somerville"](42.36,-71.15,42.43,-71.06)->.town;
.town map_to_area->.a;
(
  .town;
  node(area.a)[~"."~"."];
  way(area.a);
  rel(area.a);
);
out body geom;
