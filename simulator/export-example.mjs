// npm run build is independent of this optional, deterministic sample.
import fs from "node:fs/promises";
import {STLExporter} from "three/addons/exporters/STLExporter.js";
import {BufferGeometry, BufferAttribute, Mesh} from "three";
import {impeller, solid, place, Sections} from "./src/mesh.js";
import {defaults,Writer} from "./src/card.js";

const xyz=impeller(), model=place(solid(xyz),defaults), sections=new Sections(model);
const writer = new Writer(model.c);
for(let i=1;i<=model.c.n;i++) writer.add(sections.frame(i));
const geom=new BufferGeometry();
geom.setAttribute("position",new BufferAttribute(xyz,3));
const stl=new STLExporter().parse(new Mesh(geom),{binary:true});
await fs.writeFile("../examples/Helix.stl",new Uint8Array(stl.buffer),{flag:"wx"});
await fs.writeFile("../examples/Helix.FDP",new Uint8Array(await writer.finish().arrayBuffer()),{flag:"wx"});
