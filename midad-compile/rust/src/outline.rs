use kurbo::{BezPath, PathEl, Point};

pub const OP_M: u8 = 0;
pub const OP_L: u8 = 1;
pub const OP_Q: u8 = 2;
pub const OP_C: u8 = 3;
pub const OP_Z: u8 = 4;

#[derive(Clone, Debug)]
pub struct FlatOutline {
    pub ops: Vec<u8>,
    pub coords: Vec<f64>,
}

impl FlatOutline {
    pub fn new(ops: Vec<u8>, coords: Vec<f64>) -> Self {
        Self { ops, coords }
    }

    pub fn cmd_count(&self) -> usize {
        self.ops.len()
    }

    pub fn bbox(&self) -> [f64; 4] {
        let mut x0 = f64::INFINITY;
        let mut y0 = f64::INFINITY;
        let mut x1 = f64::NEG_INFINITY;
        let mut y1 = f64::NEG_INFINITY;
        let mut ci = 0usize;
        for &op in &self.ops {
            let n = match op {
                OP_M | OP_L => 1,
                OP_Q => 2,
                OP_C => 3,
                _ => 0,
            };
            for _ in 0..n {
                if ci + 1 < self.coords.len() {
                    let x = self.coords[ci];
                    let y = self.coords[ci + 1];
                    if x < x0 { x0 = x; }
                    if y < y0 { y0 = y; }
                    if x > x1 { x1 = x; }
                    if y > y1 { y1 = y; }
                    ci += 2;
                }
            }
        }
        if !x0.is_finite() {
            [0.0, 0.0, 0.0, 0.0]
        } else {
            [x0, y0, x1, y1]
        }
    }

    pub fn scale_translated(&self, sx: f64, sy: f64, dx: f64, dy: f64) -> Self {
        let mut out_coords = Vec::with_capacity(self.coords.len());
        let mut ci = 0usize;
        while ci + 1 < self.coords.len() {
            out_coords.push(self.coords[ci] * sx + dx);
            out_coords.push(self.coords[ci + 1] * sy + dy);
            ci += 2;
        }
        Self {
            ops: self.ops.clone(),
            coords: out_coords,
        }
    }

    pub fn flatten_rings(&self, scale: f64, ox: f64, oy: f64, quad_steps: usize) -> Vec<Vec<[f64; 2]>> {
        let mut rings: Vec<Vec<[f64; 2]>> = Vec::new();
        let mut cur: Option<[f64; 2]> = None;
        let mut start: Option<[f64; 2]> = None;
        let mut ring: Vec<[f64; 2]> = Vec::new();
        let mut ci = 0usize;
        let qn = quad_steps.max(4);
        let cn = (qn * 3 / 2).max(8);

        for &op in &self.ops {
            match op {
                OP_M => {
                    if ring.len() >= 2 {
                        if let Some(s) = start {
                            if ring.last() != Some(&s) {
                                ring.push(s);
                            }
                        }
                        rings.push(ring);
                    }
                    let p = [self.coords[ci] * scale - ox, self.coords[ci + 1] * scale - oy];
                    ci += 2;
                    cur = Some(p);
                    start = Some(p);
                    ring = vec![p];
                }
                OP_L => {
                    let p = [self.coords[ci] * scale - ox, self.coords[ci + 1] * scale - oy];
                    ci += 2;
                    cur = Some(p);
                    ring.push(p);
                }
                OP_Q => {
                    let p0 = cur.unwrap_or([0.0, 0.0]);
                    let p1 = [self.coords[ci] * scale - ox, self.coords[ci + 1] * scale - oy];
                    let p2 = [self.coords[ci + 2] * scale - ox, self.coords[ci + 3] * scale - oy];
                    ci += 4;
                    for s in 1..=qn {
                        let t = (s as f64) / (qn as f64);
                        let u = 1.0 - t;
                        ring.push([
                            u * u * p0[0] + 2.0 * u * t * p1[0] + t * t * p2[0],
                            u * u * p0[1] + 2.0 * u * t * p1[1] + t * t * p2[1],
                        ]);
                    }
                    cur = Some(p2);
                }
                OP_C => {
                    let p0 = cur.unwrap_or([0.0, 0.0]);
                    let p1 = [self.coords[ci] * scale - ox, self.coords[ci + 1] * scale - oy];
                    let p2 = [self.coords[ci + 2] * scale - ox, self.coords[ci + 3] * scale - oy];
                    let p3 = [self.coords[ci + 4] * scale - ox, self.coords[ci + 5] * scale - oy];
                    ci += 6;
                    for s in 1..=cn {
                        let t = (s as f64) / (cn as f64);
                        let u = 1.0 - t;
                        let u2 = u * u;
                        let t2 = t * t;
                        ring.push([
                            u2 * u * p0[0] + 3.0 * u2 * t * p1[0] + 3.0 * u * t2 * p2[0] + t2 * t * p3[0],
                            u2 * u * p0[1] + 3.0 * u2 * t * p1[1] + 3.0 * u * t2 * p2[1] + t2 * t * p3[1],
                        ]);
                    }
                    cur = Some(p3);
                }
                _ => {
                    if ring.len() >= 2 {
                        if let Some(s) = start {
                            if ring.last() != Some(&s) {
                                ring.push(s);
                            }
                        }
                        rings.push(ring);
                    }
                    ring = Vec::new();
                    cur = start;
                }
            }
        }
        if ring.len() >= 2 {
            if let Some(s) = start {
                if ring.last() != Some(&s) {
                    ring.push(s);
                }
            }
            rings.push(ring);
        }
        rings
    }

    pub fn contour_topology(&self) -> (usize, usize, f64) {
        self.contour_topology_min_area(1e-2)
    }

    pub fn contour_topology_upem(&self, upem: f64) -> (usize, usize, f64) {
        // Ignore sub-pixel font authoring specks (< ~0.5 px^2 at 192 px/em) while keeping tiny real features intact.
        let min_area = (upem * 0.0007).powi(2).max(1e-2);
        self.contour_topology_min_area(min_area)
    }

    pub fn contour_topology_min_area(&self, min_area: f64) -> (usize, usize, f64) {
        let rings = self.flatten_rings(1.0, 0.0, 0.0, 8);
        let valid: Vec<&Vec<[f64; 2]>> = rings
            .iter()
            .filter(|r| r.len() >= 4 && ring_signed_area(r).abs() > min_area)
            .collect();
        if valid.is_empty() {
            return (0, 0, 0.0);
        }
        let sa: Vec<f64> = valid.iter().map(|r| ring_signed_area(r)).collect();
        let areas: Vec<f64> = sa.iter().map(|a| a.abs()).collect();
        let mut order: Vec<usize> = (0..valid.len()).collect();
        order.sort_by(|&a, &b| areas[b].total_cmp(&areas[a]));

        let bboxes: Vec<[f64; 4]> = valid.iter().map(|r| ring_bbox(r)).collect();
        let mut depth = vec![0usize; valid.len()];
        for (pos, &idx) in order.iter().enumerate() {
            let ring_pts = valid[idx];
            let npts = ring_pts.len();
            let sample_cnt = npts.min(8);
            let mut d = 0usize;
            for &anc in &order[..pos] {
                // Opposite-winding nested contours (real holes/islands) can occupy up to 99.5% of parent area;
                // same-sign stacked duplicate contours within 94% area are non-nesting duplicates.
                let ratio_limit = if sa[idx] * sa[anc] > 0.0 { 0.94 } else { 0.995 };
                if areas[idx] >= areas[anc] * ratio_limit {
                    continue;
                }
                let bb = bboxes[anc];
                let rbb = bboxes[idx];
                if rbb[0] < bb[0] - 1.5 || rbb[1] < bb[1] - 1.5 || rbb[2] > bb[2] + 1.5 || rbb[3] > bb[3] + 1.5 {
                    continue;
                }
                let mut inside_votes = 0usize;
                for s in 0..sample_cnt {
                    let pt = ring_pts[(s * npts) / sample_cnt];
                    if pt[0] >= bb[0] && pt[0] <= bb[2] && pt[1] >= bb[1] && pt[1] <= bb[3] && point_in_ring(pt, valid[anc]) {
                        inside_votes += 1;
                    }
                }
                if inside_votes * 2 > sample_cnt {
                    d += 1;
                }
            }
            depth[idx] = d;
        }
        let mut outers = 0usize;
        let mut holes = 0usize;
        let mut net_area = 0.0f64;
        for i in 0..valid.len() {
            if depth[i] % 2 == 0 {
                outers += 1;
                net_area += areas[i];
            } else {
                holes += 1;
                net_area -= areas[i];
            }
        }
        (outers, holes, net_area)
    }

    pub fn to_bezpath(&self) -> BezPath {
        let mut bp = BezPath::new();
        let mut ci = 0usize;
        for &op in &self.ops {
            match op {
                OP_M => {
                    bp.move_to(Point::new(self.coords[ci], self.coords[ci + 1]));
                    ci += 2;
                }
                OP_L => {
                    bp.line_to(Point::new(self.coords[ci], self.coords[ci + 1]));
                    ci += 2;
                }
                OP_Q => {
                    bp.quad_to(
                        Point::new(self.coords[ci], self.coords[ci + 1]),
                        Point::new(self.coords[ci + 2], self.coords[ci + 3]),
                    );
                    ci += 4;
                }
                OP_C => {
                    bp.curve_to(
                        Point::new(self.coords[ci], self.coords[ci + 1]),
                        Point::new(self.coords[ci + 2], self.coords[ci + 3]),
                        Point::new(self.coords[ci + 4], self.coords[ci + 5]),
                    );
                    ci += 6;
                }
                _ => bp.close_path(),
            }
        }
        bp
    }

    pub fn from_bezpath_quant(bp: &BezPath, quant: f64) -> Self {
        let mut ops = Vec::new();
        let mut coords = Vec::new();
        let inv_q = if quant > 0.0 { 1.0 / quant } else { 1.0 };
        let snap = |v: f64| -> f64 {
            if quant > 0.0 {
                (v * quant).round() * inv_q
            } else {
                v
            }
        };
        for el in bp.elements() {
            match *el {
                PathEl::MoveTo(p) => {
                    ops.push(OP_M);
                    coords.push(snap(p.x));
                    coords.push(snap(p.y));
                }
                PathEl::LineTo(p) => {
                    ops.push(OP_L);
                    coords.push(snap(p.x));
                    coords.push(snap(p.y));
                }
                PathEl::QuadTo(c, p) => {
                    ops.push(OP_Q);
                    coords.push(snap(c.x));
                    coords.push(snap(c.y));
                    coords.push(snap(p.x));
                    coords.push(snap(p.y));
                }
                PathEl::CurveTo(c1, c2, p) => {
                    ops.push(OP_C);
                    coords.push(snap(c1.x));
                    coords.push(snap(c1.y));
                    coords.push(snap(c2.x));
                    coords.push(snap(c2.y));
                    coords.push(snap(p.x));
                    coords.push(snap(p.y));
                }
                PathEl::ClosePath => {
                    ops.push(OP_Z);
                }
            }
        }
        Self { ops, coords }
    }
}

pub fn ring_signed_area(ring: &[[f64; 2]]) -> f64 {
    let mut a = 0.0;
    for i in 0..ring.len() {
        let p = ring[i];
        let q = ring[(i + 1) % ring.len()];
        a += p[0] * q[1] - q[0] * p[1];
    }
    0.5 * a
}

pub fn ring_bbox(ring: &[[f64; 2]]) -> [f64; 4] {
    let mut x0 = f64::INFINITY;
    let mut y0 = f64::INFINITY;
    let mut x1 = f64::NEG_INFINITY;
    let mut y1 = f64::NEG_INFINITY;
    for p in ring {
        if p[0] < x0 { x0 = p[0]; }
        if p[1] < y0 { y0 = p[1]; }
        if p[0] > x1 { x1 = p[0]; }
        if p[1] > y1 { y1 = p[1]; }
    }
    [x0, y0, x1, y1]
}

pub fn point_in_ring(pt: [f64; 2], ring: &[[f64; 2]]) -> bool {
    let mut inside = false;
    let n = ring.len();
    if n < 3 {
        return false;
    }
    let mut j = n - 1;
    for i in 0..n {
        let a = ring[i];
        let b = ring[j];
        let cond = (a[1] > pt[1]) != (b[1] > pt[1]);
        if cond {
            let xint = (b[0] - a[0]) * (pt[1] - a[1]) / (b[1] - a[1] + 1e-12) + a[0];
            if pt[0] < xint {
                inside = !inside;
            }
        }
        j = i;
    }
    inside
}
