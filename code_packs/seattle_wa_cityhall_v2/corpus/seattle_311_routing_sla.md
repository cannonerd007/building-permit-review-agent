# City of Seattle 311 ("Find It, Fix It") — Departmental Routing, Emergency Escalation & SLAs

**Jurisdiction:** City of Seattle, WA — Customer Service Bureau (CSB)  

---

## [SECTION: SEA-311 §1.1] Immediate Life-Safety & 911 Emergency Dispatch Escalation
Any citizen service request describing an active life-safety hazard—including downed electrical power lines, natural gas odor/leaks, active water main breaks flooding roadways, active landslides/sinkholes threatening structures, or dark traffic signals at arterial intersections—must **never** sit in standard 311 queues. Such requests must immediately escalate (`ESCALATE` / `EMERGENCY_P0`, target dispatch `< 1 hour`) to 24/7 Emergency Operations / Seattle City Light / SPU Emergency Dispatch and advise the caller to dial `911`.

## [SECTION: SEA-311 §2.1] Seattle Department of Transportation (SDOT) Street & Right-of-Way Maintenance
Requests involving potholes on city streets, damaged or missing street/stop signs, broken streetlights, blocked bike lanes, malfunctioning pedestrian crosswalk signals, or sidewalk trip hazards route to **SDOT Street Maintenance** (`SLA: 72 hours` for arterial potholes/signals; `10 business days` for general right-of-way repairs).

## [SECTION: SEA-311 §2.2] SDCI Code Compliance — Unpermitted Construction, Land Use & Noise
Complaints alleging unpermitted residential or commercial construction (including unpermitted DADU/deck conversions), construction noise outside permitted hours (`SMC 25.08.425`), unsafe/vacant structures, or zoning/land-use violations route to **SDCI Code Compliance** (`SLA: 5 business days` for initial inspector triage).

## [SECTION: SEA-311 §2.3] Seattle Public Utilities (SPU) Illegal Dumping, Graffiti & Drainage
Reports of illegal dumping in rights-of-way/alleys, missed solid-waste/compost collections, clogged storm drains/catch basins, or graffiti on City-owned infrastructure route to **Seattle Public Utilities (SPU)** (`SLA: 72 hours` for clogged drains; `5 business days` for illegal dumping/graffiti abatement).

## [SECTION: SEA-311 §2.4] Urban Forestry & Parks — Hazardous Trees and Park Maintenance
Reports of fallen limbs, split/leaning street trees, blocked park trails, or damaged park facilities route to **SDCI / SDOT Urban Forestry & Seattle Parks and Recreation (SPR)** (`SLA: 24–72 hours` for hazardous right-of-way trees).

## [SECTION: SEA-311 §3.1] Intergovernmental Jurisdiction Boundary Referral (WSDOT / King County)
The City of Seattle Customer Service Bureau only dispatches work crews within Seattle municipal right-of-way. Issues located on Washington State highways (`I-5`, `I-90`, `SR-99`, `SR-520`) or outside Seattle city limits (e.g., Bellevue, Renton, Shoreline, unincorporated King County) must be flagged `REFERRAL_OUTSIDE_CITY` for referral to **WSDOT** or the neighboring municipality.
