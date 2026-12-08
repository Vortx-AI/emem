---
emem: pointer.v2
source: https://example.org/T43PGQ_20260328T050651_B05_20m.tif
bytes: 614982
blake3: 4vurgyuugglacaz7uzlwfvhtprgdkojxjbetj54yh3xtppk7bjnq
media_type: image/tiff; application=geotiff; profile=cloud-optimized
kind: raster
leaf: v2
units: 7
root: 2madg57lmq3rzfhudo342yqglho5q35bkcwunwkcpprwd54ta67q
table: ·
table_blake3: giuw5nc35pevy7l5nonusszos77b3l2q3dd2txusoseci3o2dkla
salted: false
provenance_class: direct_sensor
rights: open
license: CC-BY-4.0
metadata_unit: 6
---

# T43PGQ B05, test vector

Seven units. The table follows as one fenced jsonl block.

```jsonl
{"blake3":"35l4p5dmpq2es5z2dpcs25ulj3at64pmn5icwthaesaxqxnbhltq","i":0,"kind":"header","length":2688,"meta":{"provenance_class":"direct_sensor"},"offset":0}
{"blake3":"ec2n35lhnf5oatwc63eidpdjmpteadptlwjfaswbxuzbglysapfq","i":1,"kind":"chunk","length":215680,"meta":{"band":"B05","bbox":[76.840534,12.560404,77.861868,13.561612],"col":0,"level":4,"proj_bbox":[699960.0,1390200.0,809760.0,1500000.0],"provenance_class":"direct_sensor","row":0,"window":[0,0,344,344]},"offset":2688}
{"blake3":"lvriheraf6ftfubq6brpcn3ih3vlpqu747lbe7d5dun2jwga5zja","i":2,"kind":"gap","length":16,"meta":{},"offset":218368}
{"blake3":"zi3pv2gdiumhxdwuzvjoajanwmhe267jkmz22t7aceg2akxsvpuq","i":3,"kind":"chunk","length":201002,"meta":{"at":"2026-12-06T18:11:00Z","band":"B05","col":1,"level":4,"part":1,"row":0},"offset":218384}
{"blake3":"zqwbgucbwdeb2nwx7atasyx4d6eeswh5l4mtxqc2477zeeqsha7q","i":4,"kind":"index","length":4096,"meta":{},"offset":419386}
{"blake3":"mop3pdd3c642ztumklbedy43urhfqiig3iag7ucedbsa7coyzl3q","i":5,"kind":"chunk","length":190000,"meta":{"band":"B05","col":0,"datetime":"2026-03-28T05:06:51.025000Z","level":4,"row":1},"offset":423482}
{"blake3":"t7qor6pgp7cmlorjowxdcd7qyvt4ubm7vnereov2yjxtbq6i4zma","i":6,"kind":"metadata","length":1500,"meta":{"media_type":"application/json"},"offset":613482}
```
