use core::f32::consts::PI;

pub const MAX_NPC: usize = 96;
pub const NPC_STRIDE: usize = 24;
/// NPC vehicle kinds (index = mesh kind in the engine, instances are written grouped by kind):
/// 0 hybrid sedan, 1 kei wagon, 2 taxi (hybrid + roof lamp), 3 city bus, 4 minivan, 5 small EV bus,
/// 6 medium truck, 7 large truck.
pub const NPC_TYPES: usize = 11;
pub const NPC_HYBRID: u32 = 0;
pub const NPC_KEI: u32 = 1;
pub const NPC_TAXI: u32 = 2;
pub const NPC_BUS: u32 = 3;
pub const NPC_MINIVAN: u32 = 4;
pub const NPC_EVBUS: u32 = 5;
pub const NPC_TRUCK_M: u32 = 6;
pub const NPC_TRUCK_L: u32 = 7;
// rare emergency vehicles (untinted: white tint; at most NPC_MAX_POLICE / NPC_MAX_FIRE alive)
pub const NPC_POLICE: u32 = 8;
pub const NPC_FIRETRUCK: u32 = 9;
pub const NPC_ST162: u32 = 10;
pub const NPC_MAX_POLICE: usize = 2;
pub const NPC_MAX_FIRE: usize = 1;
/// Instance tint alpha for NPCs: the shader then tints only `paint` materials (1.0 = tint everything).
pub const NPC_TINT_ALPHA: f32 = 1.25;
/// Floats per pedestrian in `ped_out`: x, z, tx, tz, walk phase, speed, variant, mode.
pub const PED_STRIDE: usize = 8;
pub const MAX_PED: usize = 120;
pub const STATE_LEN: usize = 40;
const WHEELBASE: f32 = 2.75; // player car (fable52-ds hybrid: 4.60 m long, 2.75 m wheelbase, 0.339 m wheels)
const MAX_STEER: f32 = 0.60;
const KMH: f32 = 1.0 / 3.6;

// ---- event codes -----------------------------------------------------------------------------
pub const EV_COLLISION: f32 = 1.0;
pub const EV_NEAR_MISS: f32 = 2.0;
pub const EV_RED_AHEAD: f32 = 3.0;
pub const EV_RED_RUN: f32 = 4.0;
pub const EV_SPEEDING: f32 = 5.0;
pub const EV_ARRIVED: f32 = 6.0;
pub const EV_TURN_DONE: f32 = 7.0;
pub const EV_STOPPED: f32 = 8.0;
pub const EV_STREET: f32 = 9.0;
pub const EV_SCORE: f32 = 10.0;
pub const EV_WRONG_WAY: f32 = 11.0;
pub const EV_STALLED: f32 = 12.0;
pub const EV_NEED_DIR: f32 = 13.0;
pub const EV_OVERRIDE: f32 = 14.0;

#[derive(Clone, Copy, PartialEq, Debug)]
pub struct DE {
    pub e: u32,
    pub f: bool,
}

pub struct Node {
    pub x: f32,
    pub z: f32,
    pub signal: bool,
    pub edges: Vec<u32>,
    pub radius: f32,
    pub phase: f32,
    pub ax: (f32, f32),
    /// signal group: the signal nodes of one intersection (a divided road gives two or more nodes a few
    /// tens of metres apart) share one controller, so a car never meets green then red inside one junction
    pub grp: u32,
    /// false for nodes inside one-way stubs / map-edge dead ends that traffic cannot legally leave
    pub escapable: bool,
}

pub struct Edge {
    pub a: u32,
    pub b: u32,
    pub ps: usize,
    pub pc: usize,
    pub width: f32,
    pub lanes: u32,
    pub oneway: bool,
    pub maxspeed: f32,
    pub name: u32,
    pub klass: u32,
    pub len: f32,
}

#[derive(Clone, Copy, Default)]
pub struct P {
    pub x: f32,
    pub z: f32,
    pub tx: f32,
    pub tz: f32,
}

#[derive(Clone, Copy, Default)]
pub struct Turn {
    p0: (f32, f32),
    c: (f32, f32),
    p2: (f32, f32),
    len: f32,
}

struct Poly {
    ps: usize,
    pc: usize,
    bb: [f32; 4],
    active: bool,
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Mode {
    Parked,
    Drive,
    Hold,
    PullOver,
    Reverse,
    Crashed,
}

#[derive(Clone)]
struct Npc {
    de: DE,
    next: Option<DE>,
    off: f32,
    noff: f32,
    in_turn: bool,
    s: f32,
    v: f32,
    factor: f32,
    typ: u32,
    color: [f32; 3],
    ghost: f32,
    blocked: f32,
    /// what refused this car's last step: -1 = the player car, j >= 0 = NPC j, -2 = nothing (debug only)
    bby: i32,
    braking: bool,
    p: P,
    /// knocked loose by a hard hit: a free rigid body until it has come to rest and been cleared away
    fly: Option<Fly>,
}

#[derive(Clone, Copy, Default)]
struct Fly {
    /// lift of the body above its resting height
    y: f32,
    vx: f32,
    vy: f32,
    vz: f32,
    yaw: f32,
    pitch: f32,
    roll: f32,
    wy: f32,
    wp: f32,
    wr: f32,
    /// seconds spent at rest
    rest: f32,
}

/// A pedestrian on the pavement of directed edge `de` at `s`, `off` to the left of its travel (the kerb side
/// it walks on); crossings and corners are straight walks to `tgt`, after which it carries on along `next`.
#[derive(Clone)]
struct Ped {
    de: DE,
    off: f32,
    s: f32,
    x: f32,
    z: f32,
    tx: f32,
    tz: f32,
    v: f32,
    speed: f32,
    phase: f32,
    var: u32,
    /// 0 walk, 1 wait at a crossing, 2 cross, 3 round a corner
    mode: u8,
    tgt: (f32, f32),
    next: (DE, f32, f32),
    node: u32,
    wait: f32,
    /// stands still (startled by a car) for this long
    stop: f32,
}

/// Height of a vehicle's centre of rotation above its base (the body tumbles about this point).
fn fly_h(typ: u32) -> f32 {
    if World::veh_big(typ) { 1.4 } else { 0.72 }
}

/// Body axes of a tumbling vehicle in model space (+X its left, +Y up, +Z forward): (X, Y, Z).
fn fly_axes(f: &Fly) -> ([f32; 3], [f32; 3], [f32; 3]) {
    let (tx, tz) = (f.yaw.sin(), -f.yaw.cos());
    let x0 = [tz, 0.0, -tx];
    let y0 = [0.0, 1.0, 0.0];
    let z0 = [tx, 0.0, tz];
    let (cr, sr) = (f.roll.cos(), f.roll.sin());
    let x1 = [x0[0] * cr + y0[0] * sr, x0[1] * cr + y0[1] * sr, x0[2] * cr + y0[2] * sr];
    let y1 = [y0[0] * cr - x0[0] * sr, y0[1] * cr - x0[1] * sr, y0[2] * cr - x0[2] * sr];
    let (cp, sp) = (f.pitch.cos(), f.pitch.sin());
    let z2 = [z0[0] * cp + y1[0] * sp, z0[1] * cp + y1[1] * sp, z0[2] * cp + y1[2] * sp];
    let y2 = [y1[0] * cp - z0[0] * sp, y1[1] * cp - z0[1] * sp, y1[2] * cp - z0[2] * sp];
    (x1, y2, z2)
}

/// Nearest multiple of `q` (the pose a tumbling body settles into: upright, on its side, on its roof).
fn snap_to(a: f32, q: f32) -> f32 {
    (a / q).round() * q
}

pub struct Rng(u32);
impl Rng {
    fn next(&mut self) -> u32 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        self.0 = x;
        x
    }
    fn f(&mut self) -> f32 {
        (self.next() >> 8) as f32 / 16777216.0
    }
}

pub struct World {
    pub nodes: Vec<Node>,
    pub edges: Vec<Edge>,
    pts: Vec<(f32, f32)>,
    cum: Vec<f32>,
    polys: Vec<Poly>,
    cpts: Vec<(f32, f32)>,
    grid: Vec<Vec<u32>>,
    /// road segments by 32 m cell: (edge, first point of the segment) -- for "is this spot on a carriageway"
    rgrid: std::collections::HashMap<(i32, i32), Vec<(u32, u32)>>,
    /// edges within ~460 m of the player (refreshed as it moves): traffic and pedestrians spawn from these, so
    /// spawning stays as quick on a city-sized map as on a small one
    near_edges: Vec<u32>,
    near_at: (f32, f32),
    gmin: (f32, f32),
    gdim: (usize, usize),
    rng: Rng,
    /// pedestrians draw from their own stream so they never change the traffic
    prng: Rng,
    pub time: f32,
    // player
    pub x: f32,
    pub z: f32,
    pub psi: f32,
    pub v: f32,
    pub delta: f32,
    pub plan: Vec<DE>,
    offs: Vec<f32>,
    in_turn: bool,
    s: f32,
    pub mode: Mode,
    instr: u8,
    instr_at: Option<usize>,
    need_dir: bool,
    need_dir_sent: bool,
    desired: Option<f32>,
    creep: f32,
    pub stress: f32,
    off_bias: f32,
    reverse_left: f32,
    signal_manual: Option<u8>,
    signal: u8,
    lights: bool,
    horn: f32,
    look_at: u8,
    emote: u8,
    pub score: f32,
    odo: f32,
    clean_odo: f32,
    pitch: f32,
    roll: f32,
    accel: f32,
    wheel_spin: f32,
    throttle: f32,
    brake: f32,
    pub ov_steer: Option<f32>,
    pub ov_brake: f32,
    ov_time: f32,
    notice_node: i32,
    red_ev_node: i32,
    noticed: bool,
    col_cd: f32,
    miss_cd: f32,
    speed_t: f32,
    speed_cd: f32,
    wrong_cd: f32,
    idle_t: f32,
    stalled_sent: f32,
    /// signal group of the last junction entered and when (red-light grace inside one intersection)
    last_grp: u32,
    last_grp_t: f32,
    was_moving: bool,
    last_name: u32,
    uturn: bool,
    kturn: f32,
    // navigation
    dest: Option<(f32, f32)>,
    dest_edge: u32,
    dest_sl: f32,
    nav: Vec<f32>,
    /// odometer reading when the destination was set (arrival needs some driving first)
    dest_odo: f32,
    navigating: bool,
    arrived: bool,
    // info for the HUD
    light_col: u8,
    light_dist: f32,
    isect_dist: f32,
    next_turn: u8,
    // npcs
    npcs: Vec<Npc>,
    pub traffic_target: usize,
    sig_props: Vec<(u32, f32, f32)>,
    pub signal_states: Vec<u8>,
    /// pedestrian head on each signal prop's pole (crossing the approach road): 0 none, 1 walk, 2 walk flashing, 3 stop
    pub ped_states: Vec<u8>,
    // outputs
    pub state: [f32; STATE_LEN],
    pub events: Vec<f32>,
    pub events_out: Vec<f32>,
    pub npc_out: Vec<f32>,
    peds: Vec<Ped>,
    pub ped_target: usize,
    pub ped_out: Vec<f32>,
    pub npc_type_counts: [u32; NPC_TYPES],
}

fn rd_u32(d: &[u8], o: usize) -> u32 {
    u32::from_le_bytes([d[o], d[o + 1], d[o + 2], d[o + 3]])
}
fn rd_f32(d: &[u8], o: usize) -> f32 {
    f32::from_bits(rd_u32(d, o))
}
fn hash(mut x: u32) -> u32 {
    x ^= x >> 16;
    x = x.wrapping_mul(0x7feb352d);
    x ^= x >> 15;
    x = x.wrapping_mul(0x846ca68b);
    x ^ (x >> 16)
}
fn wrap_pi(mut a: f32) -> f32 {
    while a > PI {
        a -= 2.0 * PI;
    }
    while a < -PI {
        a += 2.0 * PI;
    }
    a
}
/// A vehicle footprint as a capsule: centre, unit heading, half length of the core segment, radius.
#[derive(Clone, Copy)]
struct Cap {
    x: f32,
    z: f32,
    tx: f32,
    tz: f32,
    h: f32,
    r: f32,
}

/// Closest points of two capsule cores; returns (distance, point on a, point on b).
fn cap_closest(a: Cap, b: Cap) -> (f32, (f32, f32), (f32, f32)) {
    // segments p1 + s*d1, p2 + t*d2 with s, t in [0, 1] (Ericson, Real-Time Collision Detection 5.1.9)
    let p1 = (a.x - a.tx * a.h, a.z - a.tz * a.h);
    let d1 = (a.tx * 2.0 * a.h, a.tz * 2.0 * a.h);
    let p2 = (b.x - b.tx * b.h, b.z - b.tz * b.h);
    let d2 = (b.tx * 2.0 * b.h, b.tz * 2.0 * b.h);
    let r = (p1.0 - p2.0, p1.1 - p2.1);
    let aa = d1.0 * d1.0 + d1.1 * d1.1;
    let ee = d2.0 * d2.0 + d2.1 * d2.1;
    let f = d2.0 * r.0 + d2.1 * r.1;
    let (mut s, mut t);
    if aa <= 1e-8 && ee <= 1e-8 {
        s = 0.0;
        t = 0.0;
    } else if aa <= 1e-8 {
        s = 0.0;
        t = (f / ee).clamp(0.0, 1.0);
    } else {
        let c = d1.0 * r.0 + d1.1 * r.1;
        if ee <= 1e-8 {
            t = 0.0;
            s = (-c / aa).clamp(0.0, 1.0);
        } else {
            let bb = d1.0 * d2.0 + d1.1 * d2.1;
            let den = aa * ee - bb * bb;
            s = if den > 1e-8 { ((bb * f - c * ee) / den).clamp(0.0, 1.0) } else { 0.0 };
            t = (bb * s + f) / ee;
            if t < 0.0 {
                t = 0.0;
                s = (-c / aa).clamp(0.0, 1.0);
            } else if t > 1.0 {
                t = 1.0;
                s = ((bb - c) / aa).clamp(0.0, 1.0);
            }
        }
    }
    let ca = (p1.0 + d1.0 * s, p1.1 + d1.1 * s);
    let cb = (p2.0 + d2.0 * t, p2.1 + d2.1 * t);
    (((ca.0 - cb.0).powi(2) + (ca.1 - cb.1).powi(2)).sqrt(), ca, cb)
}

/// Penetration depth of two capsules (> 0 = overlapping).
fn cap_pen(a: Cap, b: Cap) -> f32 {
    let reach = a.h + a.r + b.h + b.r;
    if (a.x - b.x).powi(2) + (a.z - b.z).powi(2) > reach * reach {
        return -1.0;
    }
    a.r + b.r - cap_closest(a, b).0
}

fn seg_closest(px: f32, pz: f32, a: (f32, f32), b: (f32, f32)) -> (f32, f32, f32, f32) {
    let (dx, dz) = (b.0 - a.0, b.1 - a.1);
    let l2 = dx * dx + dz * dz;
    let t = if l2 > 1e-9 { (((px - a.0) * dx + (pz - a.1) * dz) / l2).clamp(0.0, 1.0) } else { 0.0 };
    let (cx, cz) = (a.0 + dx * t, a.1 + dz * t);
    let d2 = (px - cx) * (px - cx) + (pz - cz) * (pz - cz);
    (cx, cz, t, d2)
}

impl World {
    pub fn new() -> Self {
        World {
            nodes: vec![],
            edges: vec![],
            pts: vec![],
            cum: vec![],
            polys: vec![],
            cpts: vec![],
            grid: vec![],
            rgrid: Default::default(),
            near_edges: vec![],
            near_at: (1e9, 1e9),
            gmin: (0.0, 0.0),
            gdim: (0, 0),
            rng: Rng(0x9E3779B9),
            prng: Rng(0x2545_f491),
            time: 0.0,
            x: 0.0,
            z: 0.0,
            psi: 0.0,
            v: 0.0,
            delta: 0.0,
            plan: vec![],
            offs: vec![],
            in_turn: false,
            s: 0.0,
            mode: Mode::Parked,
            instr: 0,
            instr_at: None,
            need_dir: false,
            need_dir_sent: false,
            desired: None,
            creep: 0.0,
            stress: 0.15,
            off_bias: 0.0,
            reverse_left: 0.0,
            signal_manual: None,
            signal: 0,
            lights: false,
            horn: 0.0,
            look_at: 0,
            emote: 0,
            score: 0.0,
            odo: 0.0,
            clean_odo: 0.0,
            pitch: 0.0,
            roll: 0.0,
            accel: 0.0,
            wheel_spin: 0.0,
            throttle: 0.0,
            brake: 0.0,
            ov_steer: None,
            ov_brake: 0.0,
            ov_time: 0.0,
            notice_node: -1,
            red_ev_node: -1,
            noticed: true,
            col_cd: 0.0,
            miss_cd: 0.0,
            speed_t: 0.0,
            speed_cd: 0.0,
            wrong_cd: 0.0,
            idle_t: 0.0,
            stalled_sent: 0.0,
            last_grp: u32::MAX,
            last_grp_t: -1e9,
            was_moving: false,
            last_name: 0,
            uturn: false,
            kturn: 0.0,
            dest: None,
            dest_edge: 0,
            dest_sl: 0.0,
            nav: vec![],
            dest_odo: 0.0,
            navigating: false,
            arrived: false,
            light_col: 0,
            light_dist: 0.0,
            isect_dist: 0.0,
            next_turn: 0,
            npcs: vec![],
            traffic_target: 40,
            sig_props: vec![],
            signal_states: vec![],
            ped_states: vec![],
            state: [0.0; STATE_LEN],
            events: vec![],
            events_out: vec![],
            npc_out: vec![],
            peds: vec![],
            ped_target: 50,
            ped_out: vec![],
            npc_type_counts: [0; NPC_TYPES],
        }
    }

    // ---------------------------------------------------------------- loading
    pub fn load_roads(&mut self, d: &[u8]) -> bool {
        if d.len() < 24 || rd_u32(d, 0) != 0x5344_5255 {
            return false;
        }
        let (nc, ec, pc) = (rd_u32(d, 8) as usize, rd_u32(d, 12) as usize, rd_u32(d, 16) as usize);
        if d.len() < 24 + nc * 12 + ec * 40 + pc * 8 {
            return false;
        }
        self.nodes.clear();
        self.edges.clear();
        self.pts.clear();
        let mut o = 24;
        for i in 0..nc {
            self.nodes.push(Node {
                x: rd_f32(d, o),
                z: rd_f32(d, o + 4),
                signal: rd_u32(d, o + 8) & 1 != 0,
                edges: vec![],
                radius: 4.0,
                phase: (hash(i as u32) % 5000) as f32 / 100.0,
                ax: (1.0, 0.0),
                grp: i as u32,
                escapable: true,
            });
            o += 12;
        }
        let po = o + ec * 40;
        for i in 0..pc {
            self.pts.push((rd_f32(d, po + i * 8), rd_f32(d, po + i * 8 + 4)));
        }
        self.cum = vec![0.0; pc];
        for i in 0..ec {
            let (a, b) = (rd_u32(d, o), rd_u32(d, o + 4));
            let (ps, n) = (rd_u32(d, o + 8) as usize, rd_u32(d, o + 12) as usize);
            let klass = rd_u32(d, o + 36).min(3);
            let mut width = rd_f32(d, o + 16);
            let mut lanes = rd_u32(d, o + 20);
            let oneway = rd_u32(d, o + 24) != 0;
            let mut ms = rd_f32(d, o + 28);
            o += 40;
            if a as usize >= nc || b as usize >= nc || n < 2 || ps + n > pc || a == b {
                continue;
            }
            if !(ms > 5.0) {
                ms = [50.0, 40.0, 30.0, 20.0][klass as usize];
            }
            if lanes == 0 {
                lanes = if oneway { 1 } else { 2 };
            }
            if !(width > 2.5) {
                width = lanes as f32 * 3.0;
            }
            let mut len = 0.0;
            for k in 1..n {
                let (p, q) = (self.pts[ps + k - 1], self.pts[ps + k]);
                len += ((q.0 - p.0).powi(2) + (q.1 - p.1).powi(2)).sqrt();
                self.cum[ps + k] = len;
            }
            if len < 0.5 {
                continue;
            }
            let id = self.edges.len() as u32;
            self.nodes[a as usize].edges.push(id);
            self.nodes[b as usize].edges.push(id);
            self.edges.push(Edge {
                a,
                b,
                ps,
                pc: n,
                width,
                lanes,
                oneway,
                maxspeed: ms.min(60.0) * KMH,
                name: rd_u32(d, i * 40 + 24 + nc * 12 + 32),
                klass,
                len,
            });
        }
        for ni in 0..self.nodes.len() {
            let mut wmax = 0.0f32;
            let mut ax = (1.0, 0.0);
            for &e in &self.nodes[ni].edges {
                let ed = &self.edges[e as usize];
                if ed.width > wmax {
                    wmax = ed.width;
                    let de = DE { e, f: ed.a as usize == ni };
                    let p = self.point(de, 0.5, 0.0);
                    ax = (p.tx, p.tz);
                }
            }
            let n = &mut self.nodes[ni];
            n.radius = if n.edges.len() <= 2 { 1.5 } else { (wmax * 0.5 + 2.0).clamp(4.0, 16.0) };
            n.ax = ax;
        }
        // group signal nodes joined by short roads into one controller (shared phase and axis)
        let nn = self.nodes.len();
        let mut par: Vec<u32> = (0..nn as u32).collect();
        fn find(par: &mut Vec<u32>, mut x: u32) -> u32 {
            while par[x as usize] != x {
                par[x as usize] = par[par[x as usize] as usize];
                x = par[x as usize];
            }
            x
        }
        for e in &self.edges {
            if e.len <= 45.0 && self.nodes[e.a as usize].signal && self.nodes[e.b as usize].signal {
                let (ra, rb) = (find(&mut par, e.a), find(&mut par, e.b));
                if ra != rb {
                    par[ra.max(rb) as usize] = ra.min(rb);
                }
            }
        }
        for i in 0..nn {
            let r = find(&mut par, i as u32);
            let (ph, ax) = (self.nodes[r as usize].phase, self.nodes[r as usize].ax);
            let n = &mut self.nodes[i];
            n.grp = r;
            if n.signal {
                n.phase = ph;
                n.ax = ax;
            }
        }
        self.mark_escapable();
        self.rgrid.clear();
        for (ei, e) in self.edges.iter().enumerate() {
            for k in 0..e.pc.saturating_sub(1) {
                let (a, b) = (self.pts[e.ps + k], self.pts[e.ps + k + 1]);
                let m = e.width * 0.5 + 2.0;
                let (x0, x1) = ((a.0.min(b.0) - m) / 32.0, (a.0.max(b.0) + m) / 32.0);
                let (z0, z1) = ((a.1.min(b.1) - m) / 32.0, (a.1.max(b.1) + m) / 32.0);
                for gx in x0.floor() as i32..=x1.floor() as i32 {
                    for gz in z0.floor() as i32..=z1.floor() as i32 {
                        self.rgrid.entry((gx, gz)).or_default().push((ei as u32, k as u32));
                    }
                }
            }
        }
        true
    }

    fn refresh_near_edges(&mut self) {
        if (self.x - self.near_at.0).hypot(self.z - self.near_at.1) < 60.0 && !self.near_edges.is_empty() {
            return;
        }
        self.near_at = (self.x, self.z);
        let r = 460.0;
        let mut mark = vec![false; self.edges.len()];
        let (cx0, cx1) = (((self.x - r) / 32.0).floor() as i32, ((self.x + r) / 32.0).floor() as i32);
        let (cz0, cz1) = (((self.z - r) / 32.0).floor() as i32, ((self.z + r) / 32.0).floor() as i32);
        for gx in cx0..=cx1 {
            for gz in cz0..=cz1 {
                if let Some(v) = self.rgrid.get(&(gx, gz)) {
                    for &(e, _) in v {
                        mark[e as usize] = true;
                    }
                }
            }
        }
        self.near_edges = (0..self.edges.len() as u32).filter(|&e| mark[e as usize]).collect();
        if self.near_edges.is_empty() {
            self.near_edges = (0..self.edges.len() as u32).collect();
        }
    }

    /// Is (x, z) on a carriageway (within `margin` of any road's edge)?
    fn on_road(&self, x: f32, z: f32, margin: f32) -> bool {
        let Some(v) = self.rgrid.get(&((x / 32.0).floor() as i32, (z / 32.0).floor() as i32)) else { return false };
        v.iter().any(|&(ei, k)| {
            let e = &self.edges[ei as usize];
            let (a, b) = (self.pts[e.ps + k as usize], self.pts[e.ps + k as usize + 1]);
            let (dx, dz) = (b.0 - a.0, b.1 - a.1);
            let l2 = (dx * dx + dz * dz).max(1e-6);
            let t = (((x - a.0) * dx + (z - a.1) * dz) / l2).clamp(0.0, 1.0);
            let (px, pz) = (a.0 + dx * t - x, a.1 + dz * t - z);
            px * px + pz * pz < (e.width * 0.5 + margin).powi(2)
        })
    }

    /// Marks the nodes belonging to (or able to reach) the main strongly-connected core of the graph.
    fn mark_escapable(&mut self) {
        let n = self.nodes.len();
        if n == 0 {
            return;
        }
        let bfs = |start: usize, reverse: bool, w: &World| -> Vec<bool> {
            let mut seen = vec![false; n];
            let mut q = vec![start];
            seen[start] = true;
            while let Some(u) = q.pop() {
                for &e in &w.nodes[u].edges {
                    let ed = &w.edges[e as usize];
                    let (from, to) = (ed.a as usize, ed.b as usize);
                    // forward: u -> v legal;  reverse: v -> u legal
                    let v = if from == u { to } else { from };
                    let legal = if !ed.oneway {
                        true
                    } else if reverse {
                        to == u
                    } else {
                        from == u
                    };
                    if legal && !seen[v] {
                        seen[v] = true;
                        q.push(v);
                    }
                }
            }
            seen
        };
        // pick the seed whose forward∩reverse reach is largest among a few well-connected candidates
        let mut cand: Vec<usize> = (0..n).collect();
        cand.sort_by_key(|&i| core::cmp::Reverse(self.nodes[i].edges.len()));
        let mut best: (usize, Vec<bool>) = (0, vec![true; n]);
        for &c in cand.iter().take(6) {
            let f = bfs(c, false, self);
            let r = bfs(c, true, self);
            let size = (0..n).filter(|&i| f[i] && r[i]).count();
            if size > best.0 {
                best = (size, r);
            }
        }
        for i in 0..n {
            self.nodes[i].escapable = best.1[i];
        }
    }

    pub fn load_colliders(&mut self, d: &[u8]) -> bool {
        if d.len() < 16 || rd_u32(d, 0) != 0x4C4F_4355 {
            return false;
        }
        // version 2: the pipeline has already removed the polygons that a drivable lane runs through
        let cleared = rd_u32(d, 4) >= 2;
        let (nc, pc) = (rd_u32(d, 8) as usize, rd_u32(d, 12) as usize);
        if d.len() < 16 + nc * 28 + pc * 8 {
            return false;
        }
        self.polys.clear();
        self.cpts.clear();
        let po = 16 + nc * 28;
        for i in 0..pc {
            self.cpts.push((rd_f32(d, po + i * 8), rd_f32(d, po + i * 8 + 4)));
        }
        let (mut minx, mut minz, mut maxx, mut maxz) = (1e9f32, 1e9f32, -1e9f32, -1e9f32);
        for i in 0..nc {
            let o = 16 + i * 28;
            let (ps, n) = (rd_u32(d, o) as usize, rd_u32(d, o + 4) as usize);
            if n < 3 || ps + n > pc {
                continue;
            }
            let mut bb = [1e9f32, 1e9, -1e9, -1e9];
            for k in ps..ps + n {
                let p = self.cpts[k];
                bb[0] = bb[0].min(p.0);
                bb[1] = bb[1].min(p.1);
                bb[2] = bb[2].max(p.0);
                bb[3] = bb[3].max(p.1);
            }
            minx = minx.min(bb[0]);
            minz = minz.min(bb[1]);
            maxx = maxx.max(bb[2]);
            maxz = maxz.max(bb[3]);
            self.polys.push(Poly { ps, pc: n, bb, active: true });
        }
        if self.polys.is_empty() {
            return true;
        }
        const C: f32 = 40.0;
        self.gmin = (minx, minz);
        self.gdim = (((maxx - minx) / C) as usize + 1, ((maxz - minz) / C) as usize + 1);
        self.grid = vec![vec![]; self.gdim.0 * self.gdim.1];
        for (i, p) in self.polys.iter().enumerate() {
            let (x0, x1) = (((p.bb[0] - minx) / C) as usize, ((p.bb[2] - minx) / C) as usize);
            let (z0, z1) = (((p.bb[1] - minz) / C) as usize, ((p.bb[3] - minz) / C) as usize);
            for gz in z0..=z1.min(self.gdim.1 - 1) {
                for gx in x0..=x1.min(self.gdim.0 - 1) {
                    self.grid[gz * self.gdim.0 + gx].push(i as u32);
                }
            }
        }
        // Roads that pass through/under a footprint (arcades, station passages): disable those
        // colliders so the car never meets an invisible wall on a drivable lane.
        for ei in 0..if cleared { 0 } else { self.edges.len() } {
            let len = self.edges[ei].len;
            let hw = self.edges[ei].width * 0.5 - 0.3;
            let steps = (len / 2.5) as usize + 1;
            for k in 0..=steps {
                let s = len * k as f32 / steps as f32;
                for off in [-hw, 0.0, hw] {
                    let p = self.point(DE { e: ei as u32, f: true }, s, off);
                    let cell = self.cell(p.x, p.z);
                    if let Some(c) = cell {
                        for j in 0..self.grid[c].len() {
                            let pi = self.grid[c][j] as usize;
                            if self.polys[pi].active && self.in_poly(pi, p.x, p.z) {
                                self.polys[pi].active = false;
                            }
                        }
                    }
                }
            }
        }
        true
    }

    fn cell(&self, x: f32, z: f32) -> Option<usize> {
        if self.gdim.0 == 0 {
            return None;
        }
        let gx = ((x - self.gmin.0) / 40.0).floor();
        let gz = ((z - self.gmin.1) / 40.0).floor();
        if gx < 0.0 || gz < 0.0 || gx as usize >= self.gdim.0 || gz as usize >= self.gdim.1 {
            return None;
        }
        Some(gz as usize * self.gdim.0 + gx as usize)
    }

    fn in_poly(&self, pi: usize, x: f32, z: f32) -> bool {
        let p = &self.polys[pi];
        if x < p.bb[0] || x > p.bb[2] || z < p.bb[1] || z > p.bb[3] {
            return false;
        }
        let mut inside = false;
        let mut j = p.ps + p.pc - 1;
        for i in p.ps..p.ps + p.pc {
            let (a, b) = (self.cpts[i], self.cpts[j]);
            if (a.1 > z) != (b.1 > z) && x < (b.0 - a.0) * (z - a.1) / (b.1 - a.1) + a.0 {
                inside = !inside;
            }
            j = i;
        }
        inside
    }

    pub fn init(&mut self, seed: u32, traffic: usize) {
        self.rng = Rng(seed | 1);
        self.prng = Rng((seed ^ 0x9e37_79b9) | 1);
        self.traffic_target = traffic.min(MAX_NPC);
        self.npcs.clear();
        self.peds.clear();
        self.time = (seed % 977) as f32;
    }

    // ---------------------------------------------------------------- geometry on the graph
    pub fn len(&self, de: DE) -> f32 {
        self.edges[de.e as usize].len
    }
    fn end_node(&self, de: DE) -> u32 {
        let e = &self.edges[de.e as usize];
        if de.f { e.b } else { e.a }
    }
    fn start_node(&self, de: DE) -> u32 {
        let e = &self.edges[de.e as usize];
        if de.f { e.a } else { e.b }
    }
    fn r_end(&self, de: DE) -> f32 {
        self.nodes[self.end_node(de) as usize].radius.min(self.len(de) * 0.45)
    }
    fn r_start(&self, de: DE) -> f32 {
        self.nodes[self.start_node(de) as usize].radius.min(self.len(de) * 0.45)
    }
    /// Lane-centre offset to the left of the travel direction; lane 0 = kerb-side (left) lane.
    fn lane_off(&self, e: u32, lane: u32) -> f32 {
        let ed = &self.edges[e as usize];
        let (n_dir, total) = if ed.oneway { (ed.lanes, ed.lanes) } else { ((ed.lanes / 2).max(1), ed.lanes.max(2)) };
        let lw = ed.width / total as f32;
        let k = lane.min(n_dir - 1) as f32;
        if ed.oneway && ed.lanes == 1 {
            0.0
        } else {
            // keep at least ~1.7 m between the lane centre and the road edge on narrow streets
            (ed.width * 0.5 - lw * (k + 0.5)).min((ed.width * 0.5 - 1.7).max(0.0))
        }
    }
    /// Two-way street too narrow for two cars side by side (both lanes collapse onto the centre line): NPC
    /// traffic stays off it, so the player never meets a car head-on that neither can pass.
    fn narrow(&self, e: u32) -> bool {
        let ed = &self.edges[e as usize];
        !ed.oneway && ed.width < 5.4
    }
    fn n_dir(&self, e: u32) -> u32 {
        let ed = &self.edges[e as usize];
        if ed.oneway { ed.lanes } else { (ed.lanes / 2).max(1) }
    }
    fn player_off(&self, e: u32) -> f32 {
        self.lane_off(e, if self.n_dir(e) >= 3 { 1 } else { 0 })
    }

    /// Point at arc-length `s` (in travel direction) of a directed edge, shifted `off` m to the left.
    pub fn point(&self, de: DE, s: f32, off: f32) -> P {
        let e = &self.edges[de.e as usize];
        let sl = (if de.f { s } else { e.len - s }).clamp(0.0, e.len);
        let mut i = 0;
        while i + 2 < e.pc && self.cum[e.ps + i + 1] < sl {
            i += 1;
        }
        let (a, b) = (self.pts[e.ps + i], self.pts[e.ps + i + 1]);
        let (c0, c1) = (self.cum[e.ps + i], self.cum[e.ps + i + 1]);
        let t = if c1 > c0 { (sl - c0) / (c1 - c0) } else { 0.0 };
        let l = (c1 - c0).max(1e-6);
        let (mut tx, mut tz) = ((b.0 - a.0) / l, (b.1 - a.1) / l);
        if !de.f {
            tx = -tx;
            tz = -tz;
        }
        P { x: a.0 + (b.0 - a.0) * t + tz * off, z: a.1 + (b.1 - a.1) * t - tx * off, tx, tz }
    }

    /// Projects a point on a directed edge → (s along travel dir, lateral offset to the left, distance).
    pub fn project(&self, de: DE, x: f32, z: f32) -> (f32, f32, f32) {
        let e = &self.edges[de.e as usize];
        let mut best = (0.0, 0.0, 1e18f32);
        for i in 0..e.pc - 1 {
            let (a, b) = (self.pts[e.ps + i], self.pts[e.ps + i + 1]);
            let (cx, cz, t, d2) = seg_closest(x, z, a, b);
            if d2 < best.2 {
                let sl = self.cum[e.ps + i] + (self.cum[e.ps + i + 1] - self.cum[e.ps + i]) * t;
                let l = (self.cum[e.ps + i + 1] - self.cum[e.ps + i]).max(1e-6);
                let (mut tx, mut tz) = ((b.0 - a.0) / l, (b.1 - a.1) / l);
                if !de.f {
                    tx = -tx;
                    tz = -tz;
                }
                let lat = (x - cx) * tz + (z - cz) * (-tx);
                best = (if de.f { sl } else { e.len - sl }, lat, d2);
            }
        }
        (best.0, best.1, best.2.sqrt())
    }

    fn turn_geom(&self, a: DE, oa: f32, b: DE, ob: f32) -> Turn {
        let p0 = self.point(a, self.len(a) - self.r_end(a), oa);
        let p2 = self.point(b, self.r_start(b), ob);
        let det = p0.tx * (-p2.tz) - p0.tz * (-p2.tx);
        let (dx, dz) = (p2.x - p0.x, p2.z - p0.z);
        let chord = (dx * dx + dz * dz).sqrt();
        let c = if det.abs() > 0.08 {
            // p0 + t0*u = p2 - t2*w
            let u = (dx * (-p2.tz) - dz * (-p2.tx)) / det;
            let u = u.clamp(0.0, chord * 1.5);
            (p0.x + p0.tx * u, p0.z + p0.tz * u)
        } else if p0.tx * p2.tx + p0.tz * p2.tz < -0.5 {
            // U-turn: bulge forward
            ((p0.x + p2.x) * 0.5 + p0.tx * chord * 0.9, (p0.z + p2.z) * 0.5 + p0.tz * chord * 0.9)
        } else {
            ((p0.x + p2.x) * 0.5, (p0.z + p2.z) * 0.5)
        };
        let l1 = ((c.0 - p0.x).powi(2) + (c.1 - p0.z).powi(2)).sqrt();
        let l2 = ((c.0 - p2.x).powi(2) + (c.1 - p2.z).powi(2)).sqrt();
        Turn { p0: (p0.x, p0.z), c, p2: (p2.x, p2.z), len: ((l1 + l2 + chord) * 0.5).max(0.5) }
    }

    fn bez(t: &Turn, u: f32) -> P {
        let u = u.clamp(0.0, 1.0);
        let v = 1.0 - u;
        let x = v * v * t.p0.0 + 2.0 * v * u * t.c.0 + u * u * t.p2.0;
        let z = v * v * t.p0.1 + 2.0 * v * u * t.c.1 + u * u * t.p2.1;
        let dx = 2.0 * v * (t.c.0 - t.p0.0) + 2.0 * u * (t.p2.0 - t.c.0);
        let dz = 2.0 * v * (t.c.1 - t.p0.1) + 2.0 * u * (t.p2.1 - t.c.1);
        let l = (dx * dx + dz * dz).sqrt().max(1e-6);
        P { x, z, tx: dx / l, tz: dz / l }
    }

    /// Walks `d` metres along a plan from (i, in_turn, s). Returns the pose and the new cursor.
    fn walk(&self, plan: &[DE], offs: &[f32], mut i: usize, mut in_turn: bool, mut s: f32, d: f32) -> (P, usize, bool, f32) {
        s += d;
        for _ in 0..8 {
            if in_turn && i + 1 < plan.len() {
                let t = self.turn_geom(plan[i], offs[i], plan[i + 1], offs[i + 1]);
                if s < t.len {
                    return (Self::bez(&t, s / t.len), i, true, s);
                }
                s -= t.len;
                i += 1;
                in_turn = false;
                s += self.r_start(plan[i]);
                continue;
            }
            let l = self.len(plan[i]);
            let lim = l - self.r_end(plan[i]);
            if s <= lim || i + 1 >= plan.len() {
                let sc = s.min(l);
                return (self.point(plan[i], sc, offs[i]), i, false, sc);
            }
            s -= lim;
            in_turn = true;
        }
        (self.point(plan[i], s.min(self.len(plan[i])), offs[i]), i, false, s)
    }

    /// 0 none, 1 green, 2 yellow, 3 red for traffic approaching `node` travelling along (tx,tz).
    pub fn light(&self, node: u32, tx: f32, tz: f32) -> u8 {
        let n = &self.nodes[node as usize];
        if !n.signal {
            return 0;
        }
        let axis_a = (tx * n.ax.0 + tz * n.ax.1).abs() > 0.7071;
        let t = (self.time + n.phase) % 50.0;
        let tt = if axis_a { t } else { (t + 25.0) % 50.0 };
        if tt < 20.0 {
            1
        } else if tt < 23.0 {
            2
        } else {
            3
        }
    }

    /// Pedestrian lamp for people walking along (wx,wz) across `node`: they go with the parallel vehicle green
    /// (walk for its first 16 s, flashing for the last 4 s, stop from its amber on). 0 none, 1 walk, 2 flash, 3 stop.
    pub fn ped_light(&self, node: u32, wx: f32, wz: f32) -> u8 {
        let n = &self.nodes[node as usize];
        if !n.signal {
            return 0;
        }
        let axis_a = (wx * n.ax.0 + wz * n.ax.1).abs() > 0.7071;
        let t = (self.time + n.phase) % 50.0;
        let tt = if axis_a { t } else { (t + 25.0) % 50.0 };
        if tt < 16.0 {
            1
        } else if tt < 20.0 {
            2
        } else {
            3
        }
    }

    /// Outgoing directed edges at the end of `de` with their signed turn angle (left positive).
    fn candidates(&self, de: DE) -> Vec<(DE, f32)> {
        let n = self.end_node(de);
        let pe = self.point(de, self.len(de), 0.0);
        let mut out = vec![];
        let mut uturn = None;
        for &e2 in &self.nodes[n as usize].edges {
            let ed = &self.edges[e2 as usize];
            let f = ed.a == n;
            if ed.oneway && !f {
                continue;
            }
            let c = DE { e: e2, f };
            let p = self.point(c, 0.0, 0.0);
            let ang = (p.tx * pe.tz + p.tz * (-pe.tx)).atan2(p.tx * pe.tx + p.tz * pe.tz);
            if e2 == de.e {
                uturn = Some((c, PI));
            } else {
                out.push((c, ang));
            }
        }
        // never wander into a one-way stub that cannot be left again (unless there is no alternative)
        if out.iter().any(|(c, _)| self.nodes[self.end_node(*c) as usize].escapable) {
            out.retain(|(c, _)| self.nodes[self.end_node(*c) as usize].escapable);
        }
        if out.is_empty() {
            // dead end: turn around, even against a one-way stub cut off by the map border
            out.push(uturn.unwrap_or((DE { e: de.e, f: !de.f }, PI)));
        }
        out
    }

    fn choose(&self, de: DE, instr: u8) -> Option<(DE, f32)> {
        let c = self.candidates(de);
        let pick = |f: &dyn Fn(f32) -> f32| {
            let mut best: Option<(DE, f32)> = None;
            let mut bs = 1e9;
            for &(d, a) in &c {
                let sc = f(a);
                if sc < bs {
                    bs = sc;
                    best = Some((d, a));
                }
            }
            best
        };
        match instr {
            1 => pick(&|a| if a > 0.45 && a < 2.9 { (a - PI / 2.0).abs() } else { 1e9 }),
            2 => pick(&|a| if a < -0.45 && a > -2.9 { (a + PI / 2.0).abs() } else { 1e9 }),
            3 => pick(&|a| if a.abs() < 0.85 { a.abs() } else { 1e9 }),
            _ => pick(&|a| a.abs()),
        }
    }

    fn nav_choose(&self, de: DE) -> Option<(DE, f32)> {
        let c = self.candidates(de);
        let mut best = None;
        let mut bc = 1e18;
        for &(d, a) in &c {
            let ed = &self.edges[d.e as usize];
            let mut cost = ed.len + self.nav.get(self.end_node(d) as usize).copied().unwrap_or(1e9);
            if d.e == self.dest_edge {
                cost = cost.min(if d.f { self.dest_sl } else { ed.len - self.dest_sl });
            }
            if a.abs() > 3.0 {
                cost += 400.0;
            }
            if cost < bc {
                bc = cost;
                best = Some((d, a));
            }
        }
        best
    }

    fn nearest_edge(&self, x: f32, z: f32, heading: Option<(f32, f32)>) -> Option<(DE, f32, f32)> {
        let mut best = None;
        let mut bd = 1e18;
        for i in 0..self.edges.len() {
            let de = DE { e: i as u32, f: true };
            let (s, _lat, d) = self.project(de, x, z);
            if d < bd {
                bd = d;
                best = Some((de, s, d));
            }
        }
        let (mut de, mut s, d) = best?;
        if let Some((hx, hz)) = heading {
            let p = self.point(de, s, 0.0);
            let fwd_ok = p.tx * hx + p.tz * hz >= 0.0;
            if !fwd_ok {
                de = DE { e: de.e, f: false };
                s = self.len(de) - s;
            }
        }
        Some((de, s, d))
    }

    // ---------------------------------------------------------------- player set-up
    pub fn spawn(&mut self, x: f32, z: f32, psi: f32) {
        let h = (psi.sin(), -psi.cos());
        if let Some((de, s, _)) = self.nearest_edge(x, z, Some(h)) {
            let off = self.player_off(de.e);
            let p = self.point(de, s, off);
            self.x = p.x;
            self.z = p.z;
            self.psi = p.tx.atan2(-p.tz);
            self.plan = vec![de];
            self.offs = vec![off];
            self.s = s;
            self.in_turn = false;
            self.last_name = self.edges[de.e as usize].name;
        } else {
            self.x = x;
            self.z = z;
            self.psi = psi;
        }
        self.v = 0.0;
        self.delta = 0.0;
        self.mode = Mode::Parked;
        // a fresh start: nothing of the previous drive (pending turn, set speed, three-point turn, latched
        // indicator / brake, red-light bookkeeping ...) carries over to the new spot
        self.instr = 0;
        self.instr_at = None;
        self.need_dir = false;
        self.need_dir_sent = false;
        self.desired = None;
        self.creep = 0.0;
        self.off_bias = 0.0;
        self.reverse_left = 0.0;
        self.signal_manual = None;
        self.signal = 0;
        self.horn = 0.0;
        self.brake = 0.0;
        self.throttle = 0.0;
        self.accel = 0.0;
        self.pitch = 0.0;
        self.roll = 0.0;
        self.ov_steer = None;
        self.ov_brake = 0.0;
        self.ov_time = 0.0;
        self.notice_node = -1;
        self.red_ev_node = -1;
        self.noticed = true;
        self.was_moving = false;
        self.uturn = false;
        self.kturn = 0.0;
        self.idle_t = 0.0;
        self.stalled_sent = 0.0;
        self.stress = 0.15;
        self.replan();
    }

    fn reanchor(&mut self) {
        let h = (self.psi.sin(), -self.psi.cos());
        if let Some((de, s, _)) = self.nearest_edge(self.x, self.z, Some(h)) {
            self.plan = vec![de];
            self.offs = vec![self.player_off(de.e)];
            self.s = s;
            self.in_turn = false;
            self.instr_at = None;
            let ed = &self.edges[de.e as usize];
            if ed.oneway && !de.f && self.wrong_cd <= 0.0 {
                self.wrong_cd = 12.0;
                self.ev(EV_WRONG_WAY, 0.0, 0.0, 0.0);
                self.add_score(-80.0, 6.0);
            }
            self.replan();
        }
    }

    fn replan(&mut self) {
        if self.plan.is_empty() {
            return;
        }
        let keep = if self.in_turn { 2.min(self.plan.len()) } else { 1 };
        self.plan.truncate(keep);
        if let Some(i) = self.instr_at {
            if i >= keep {
                self.instr_at = None;
            }
        }
        self.need_dir = false;
        while self.plan.len() < 4 {
            let prev = *self.plan.last().unwrap();
            let idx = self.plan.len();
            let mut pick = None;
            if self.navigating && self.dest.is_some() {
                pick = self.nav_choose(prev);
            } else if self.instr >= 1 && self.instr <= 3 && self.instr_at.is_none() {
                if let Some(c) = self.choose(prev, self.instr) {
                    pick = Some(c);
                    self.instr_at = Some(idx);
                }
            }
            if pick.is_none() {
                pick = self.choose(prev, 0);
                if let Some((_, a)) = pick {
                    // A novice does not decide at a T-junction on her own: she stops and asks.
                    if a.abs() > 1.05 && !(self.navigating && self.dest.is_some()) && self.candidates(prev).len() > 1 {
                        if idx == 1 {
                            self.need_dir = true;
                        }
                        break;
                    }
                }
            }
            match pick {
                Some((d, _)) => self.plan.push(d),
                None => {
                    if idx == 1 {
                        self.need_dir = true;
                    }
                    break;
                }
            }
        }
        if !self.need_dir {
            self.need_dir_sent = false;
        }
        self.offs = self.plan.iter().map(|d| self.player_off(d.e)).collect();
    }

    pub fn set_dest(&mut self, d: Option<(f32, f32)>) {
        self.dest = d;
        self.dest_odo = self.odo;
        self.arrived = false;
        // retargeting (next checkpoint) keeps following the route; only clearing the destination stops navigation
        if d.is_none() {
            self.navigating = false;
        }
        if let Some((x, z)) = d {
            if let Some((de, s, _)) = self.nearest_edge(x, z, None) {
                self.dest_edge = de.e;
                self.dest_sl = s;
                // Reverse Dijkstra: nav[n] = cost from node n to the destination point.
                let n = self.nodes.len();
                self.nav = vec![1e9; n];
                let ed = &self.edges[de.e as usize];
                let mut heap = std::collections::BinaryHeap::new();
                self.nav[ed.a as usize] = s;
                heap.push((core::cmp::Reverse((s * 10.0) as u32), ed.a));
                if !ed.oneway {
                    self.nav[ed.b as usize] = ed.len - s;
                    heap.push((core::cmp::Reverse(((ed.len - s) * 10.0) as u32), ed.b));
                }
                while let Some((core::cmp::Reverse(c), u)) = heap.pop() {
                    let cu = self.nav[u as usize];
                    if c as f32 / 10.0 > cu + 0.2 {
                        continue;
                    }
                    for &e in &self.nodes[u as usize].edges {
                        let ed = &self.edges[e as usize];
                        // traversal p -> u must be legal
                        let p = if ed.b == u {
                            ed.a
                        } else if !ed.oneway {
                            ed.b
                        } else {
                            continue;
                        };
                        let nc = cu + ed.len;
                        if nc < self.nav[p as usize] {
                            self.nav[p as usize] = nc;
                            heap.push((core::cmp::Reverse((nc * 10.0) as u32), p));
                        }
                    }
                }
            }
        }
        self.replan();
    }

    fn ev(&mut self, t: f32, a: f32, b: f32, c: f32) {
        if self.events.len() < 4 * 64 {
            self.events.extend_from_slice(&[t, a, b, c]);
        }
    }
    fn add_score(&mut self, delta: f32, reason: f32) {
        // not clamped at 0: a penalty must always cost something (mission results are score deltas)
        self.score += delta;
        let total = self.score;
        self.ev(EV_SCORE, delta, reason, total);
    }

    // ---------------------------------------------------------------- coach commands
    /// Returns 0 = ok, 1 = unknown, 2 = road too narrow, 3 = one-way, 4 = no destination,
    /// 5 = not possible while moving fast, 6 = already doing that.
    pub fn command(&mut self, code: u32, arg: f32) -> u32 {
        self.idle_t = 0.0;
        match code {
            1 => {
                if self.mode == Mode::Drive && self.v > 0.5 {
                    return 6;
                }
                self.mode = Mode::Drive;
                self.off_bias_target_reset();
                if self.signal_manual == Some(3) {
                    self.signal_manual = None;
                }
                if self.need_dir {
                    self.replan();
                }
            }
            2 => self.mode = Mode::Hold,
            3 => {
                self.mode = Mode::Hold;
                self.brake = 2.0;
                self.stress = (self.stress + 0.15).min(1.0);
            }
            4 => {
                self.desired = Some((arg.clamp(5.0, 80.0)) * KMH);
                self.creep = 0.0;
            }
            5 => {
                let base = self.desired.unwrap_or(self.cur_limit());
                self.desired = Some((base + 10.0 * KMH).min(80.0 * KMH));
                if self.mode == Mode::Parked || self.mode == Mode::Hold {
                    self.mode = Mode::Drive;
                }
            }
            6 => {
                let base = self.desired.unwrap_or(self.cur_limit()).min(self.v.max(15.0 * KMH) + 2.0);
                self.desired = Some((base - 10.0 * KMH).max(10.0 * KMH));
                self.creep = 0.0;
            }
            7 | 8 | 9 => {
                self.instr = (code - 6) as u8;
                self.instr_at = None;
                self.navigating = false;
                self.replan();
            }
            10 => {
                if self.plan.is_empty() {
                    return 1;
                }
                let cur = self.plan[0];
                let ed = &self.edges[cur.e as usize];
                if ed.oneway {
                    return 3;
                }
                if self.v > 8.5 {
                    return 5;
                }
                if ed.width < 9.5 {
                    // too narrow for a single sweep: three-point turn
                    self.start_kturn();
                    if self.mode != Mode::Drive {
                        self.mode = Mode::Drive;
                    }
                    return 0;
                }
                let s = if self.in_turn { self.len(cur) - self.r_end(cur) } else { self.s };
                let rev = DE { e: cur.e, f: !cur.f };
                self.plan = vec![rev];
                self.s = self.len(rev) - s;
                self.in_turn = false;
                self.instr = 0;
                self.instr_at = None;
                self.uturn = true;
                self.signal_manual = Some(2);
                if self.mode != Mode::Drive {
                    self.mode = Mode::Drive;
                }
                self.replan();
            }
            11 => {
                self.mode = Mode::PullOver;
                self.signal_manual = Some(1);
            }
            12 => {
                if self.v > 1.5 {
                    return 5;
                }
                self.mode = Mode::Reverse;
                self.reverse_left = if arg > 0.5 { arg.min(30.0) } else { 5.0 };
            }
            13 => {
                let a = arg as i32;
                // 0 = "off": back to automatic indicators (a latched Some(0) would silence them for the rest of the drive)
                self.signal_manual = if a <= 0 { None } else { Some(a.min(3) as u8) };
                self.signal = self.signal_manual.unwrap_or(0);
            }
            14 => self.horn = 0.7,
            15 => self.lights = arg > 0.5,
            16 => {
                if arg > 0.5 {
                    if self.dest.is_none() {
                        return 4;
                    }
                    self.navigating = true;
                    self.arrived = false;
                    self.instr = 0;
                    self.instr_at = None;
                    if self.mode == Mode::Parked || self.mode == Mode::Hold {
                        self.mode = Mode::Drive;
                    }
                } else {
                    self.navigating = false;
                }
                self.replan();
            }
            17 => self.look_at = arg as u8,
            18 => self.emote = arg as u8,
            _ => return 1,
        }
        0
    }

    fn off_bias_target_reset(&mut self) {}

    /// Turn around on the spot (abstracted three-point turn) and continue the other way.
    fn start_kturn(&mut self) {
        let turning = self.in_turn && self.plan.len() >= 2;
        let cur = if turning { self.plan[1] } else { self.plan[0] };
        let s = if turning { self.r_start(cur) } else { self.s };
        let rev = DE { e: cur.e, f: !cur.f };
        self.plan = vec![rev];
        self.s = (self.len(rev) - s).clamp(0.0, self.len(rev));
        self.in_turn = false;
        self.instr = 0;
        self.instr_at = None;
        self.kturn = PI;
        self.signal_manual = Some(2);
        self.replan();
    }

    fn cur_limit(&self) -> f32 {
        self.plan.first().map(|d| self.edges[d.e as usize].maxspeed).unwrap_or(30.0 * KMH)
    }

    // ---------------------------------------------------------------- simulation step
    pub fn step(&mut self, dt: f32) {
        if !(dt > 0.0) {
            return;
        }
        self.time += dt;
        if !self.plan.is_empty() {
            self.step_player(dt);
        }
        if !self.edges.is_empty() {
            self.refresh_near_edges();
        }
        self.step_npcs(dt);
        self.step_peds(dt);
        self.write_out();
    }

    fn shift_plan(&mut self) {
        self.plan.remove(0);
        self.in_turn = false;
        self.s = self.r_start(self.plan[0]);
        if let Some(i) = self.instr_at {
            if i <= 1 {
                self.ev(EV_TURN_DONE, self.instr as f32, 0.0, 0.0);
                self.instr = 0;
                self.instr_at = None;
                self.signal_manual = None;
                self.add_score(20.0, 7.0);
            } else {
                self.instr_at = Some(i - 1);
            }
        }
        let name = self.edges[self.plan[0].e as usize].name;
        if name != self.last_name {
            self.last_name = name;
            if name != 0 {
                self.ev(EV_STREET, name as f32, 0.0, 0.0);
            }
        }
        // forget a signal only once we have actually driven past it
        let passed = self.start_node(self.plan[0]) as i32;
        if self.notice_node == passed {
            self.notice_node = -1;
        }
        if self.red_ev_node == passed {
            self.red_ev_node = -1;
        }
        self.replan();
    }

    fn step_player(&mut self, dt: f32) {
        if self.kturn > 0.0 && self.v.abs() < 0.6 {
            // three-point turn: rotate in place while shuffling onto the opposite lane
            self.v = 0.0;
            let rot = self.kturn.min(0.8 * dt);
            self.kturn -= rot;
            self.psi = wrap_pi(self.psi + rot);
            let p = self.point(self.plan[0], self.s, self.offs[0]);
            let (dx, dz) = (p.x - self.x, p.z - self.z);
            let d = (dx * dx + dz * dz).sqrt();
            if d > 0.02 {
                let st = (1.3 * dt).min(d);
                self.x += dx / d * st;
                self.z += dz / d * st;
            }
            let phase = (self.kturn * 3.0).sin();
            self.delta += ((if phase > 0.0 { -MAX_STEER } else { MAX_STEER }) - self.delta).clamp(-1.4 * dt, 1.4 * dt);
            self.wheel_spin = (self.wheel_spin + phase * 1.2 * dt / 0.339) % (2.0 * PI);
            self.accel *= 0.9;
            self.throttle = 0.1;
            self.brake = 0.0;
            if self.kturn <= 0.0 {
                self.kturn = 0.0;
                self.signal_manual = None;
                self.psi = p.tx.atan2(-p.tz);
                self.ev(EV_TURN_DONE, 4.0, 0.0, 0.0);
            }
            self.signal = 2;
            return;
        }
        let fwd = (self.psi.sin(), -self.psi.cos());
        // --- 1. progress along the plan
        let cur = self.plan[0];
        let mut lat_err = 0.0;
        if self.in_turn && self.plan.len() >= 2 {
            let t = self.turn_geom(cur, self.offs[0], self.plan[1], self.offs[1]);
            let u0 = self.s / t.len;
            let mut bu = u0;
            let mut bd = 1e18;
            for k in 0..=14 {
                let u = (u0 - 0.1 + k as f32 * 0.03).clamp(0.0, 1.0);
                let p = Self::bez(&t, u);
                let d = (p.x - self.x).powi(2) + (p.z - self.z).powi(2);
                if d < bd {
                    bd = d;
                    bu = u;
                }
            }
            self.s = bu * t.len;
            lat_err = bd.sqrt();
            let (sn, _, _) = self.project(self.plan[1], self.x, self.z);
            if bu >= 0.96 || (bu > 0.5 && sn > self.r_start(self.plan[1]) + 0.5) {
                self.shift_plan();
            }
        } else {
            self.in_turn = false;
            let (s, lat, _) = self.project(cur, self.x, self.z);
            self.s = s;
            lat_err = (lat - self.offs[0] - self.off_bias).abs();
            let lim = self.len(cur) - self.r_end(cur);
            if s >= lim && self.plan.len() >= 2 && self.v >= 0.0 {
                // entering the junction
                let p = self.point(cur, self.len(cur), 0.0);
                let n = self.end_node(cur);
                let g = self.nodes[n as usize].grp;
                let same_junction = g == self.last_grp && self.time - self.last_grp_t < 15.0;
                self.last_grp = g;
                self.last_grp_t = self.time;
                if !same_junction && self.light(n, p.tx, p.tz) == 3 && self.v > 1.5 {
                    self.ev(EV_RED_RUN, 0.0, 0.0, 0.0);
                    self.add_score(-150.0, 2.0);
                    self.stress = (self.stress + 0.25).min(1.0);
                    self.clean_odo = 0.0;
                }
                self.in_turn = true;
                self.s = 0.0;
            }
        }
        // --- 2. lost? re-anchor to the nearest lane matching our heading
        let cur = self.plan[0];
        let pcur = if self.in_turn && self.plan.len() >= 2 {
            let t = self.turn_geom(cur, self.offs[0], self.plan[1], self.offs[1]);
            Self::bez(&t, self.s / t.len)
        } else {
            self.point(cur, self.s, 0.0)
        };
        let head_dot = pcur.tx * fwd.0 + pcur.tz * fwd.1;
        if self.uturn && head_dot > 0.5 {
            self.uturn = false;
            self.signal_manual = None;
            self.ev(EV_TURN_DONE, 4.0, 0.0, 0.0);
        }
        if !self.uturn && self.kturn <= 0.0 && !self.in_turn && self.mode != Mode::Reverse && (lat_err > 9.0 || (head_dot < -0.6 && self.v > 1.0)) {
            self.reanchor();
        }
        let cur = self.plan[0];
        let limit = self.edges[cur.e as usize].maxspeed;

        // --- 3. look ahead along the plan: lights, turns, dead ends
        let mut v_cap = 1e9f32;
        self.light_col = 0;
        self.light_dist = 0.0;
        self.next_turn = 0;
        let in_turn = self.in_turn && self.plan.len() >= 2;
        let start_i = if in_turn { 1 } else { 0 };
        // `dist` = distance from the car to the end node of plan[i]
        let mut dist = if in_turn {
            let t = self.turn_geom(self.plan[0], self.offs[0], self.plan[1], self.offs[1]);
            t.len - self.s - self.r_start(self.plan[1])
        } else {
            -self.s
        };
        let mut turn_set = false;
        let mut stop_min = 1e9f32;
        let mut do_kturn = false;
        let mut prev_grp = u32::MAX;
        for i in start_i..self.plan.len() {
            let de = self.plan[i];
            dist += self.len(de);
            if i == start_i {
                self.isect_dist = dist.max(0.0);
            }
            if dist > 160.0 {
                break;
            }
            let n = self.end_node(de);
            let pe = self.point(de, self.len(de), 0.0);
            let stop_d = dist - self.r_end(de) - 4.0;
            // traffic light (the second stop line of an intersection already entered does not count)
            let g = self.nodes[n as usize].grp;
            let inside = self.nodes[n as usize].signal && (g == prev_grp || (i == start_i && g == self.last_grp && self.time - self.last_grp_t < 15.0 && self.nodes[self.start_node(de) as usize].grp == g));
            if self.nodes[n as usize].signal {
                prev_grp = g;
            }
            if self.light_col == 0 && !inside {
                let col = self.light(n, pe.tx, pe.tz);
                if col != 0 {
                    self.light_col = col;
                    self.light_dist = stop_d.max(0.0);
                    if col >= 2 && stop_d > -2.0 {
                        if self.notice_node != n as i32 && stop_d < 75.0 {
                            self.notice_node = n as i32;
                            let p_notice = 0.78 - 0.45 * self.stress;
                            self.noticed = self.rng.f() < p_notice;
                        }
                        if col == 3 && stop_d < 75.0 && self.v > 3.0 && self.red_ev_node != n as i32 {
                            self.red_ev_node = n as i32;
                            self.ev(EV_RED_AHEAD, stop_d.max(0.0), if self.noticed { 1.0 } else { 0.0 }, 0.0);
                        }
                        let can_stop = self.v * self.v / (2.0 * 4.5) < stop_d + 2.0;
                        if self.noticed && self.notice_node == n as i32 && (col == 3 || can_stop) {
                            v_cap = v_cap.min((2.0 * 2.6 * stop_d.max(0.0)).sqrt());
                            stop_min = stop_min.min(stop_d);
                            if stop_d < 0.8 {
                                v_cap = 0.0;
                            }
                        }
                    } else if col == 1 && self.notice_node == n as i32 {
                        self.notice_node = -1;
                        self.red_ev_node = -1;
                    }
                }
            }
            // upcoming turn
            let dead_end = i + 1 < self.plan.len() && self.plan[i + 1].e == de.e;
            if i + 1 < self.plan.len() && !dead_end {
                let pn = self.point(self.plan[i + 1], 0.0, 0.0);
                let ang = (pn.tx * pe.tz + pn.tz * (-pe.tx)).atan2(pn.tx * pe.tx + pn.tz * pe.tz);
                let a = ang.abs();
                if a > 0.3 {
                    let v_turn = if a > 2.4 { 2.2 } else if a > 1.0 { 3.9 } else { 8.5 - (a - 0.3) * 6.0 };
                    let d = (dist - self.r_end(de) - 2.0).max(0.0);
                    v_cap = v_cap.min((v_turn * v_turn + 2.0 * 1.8 * d).sqrt());
                    if !turn_set {
                        turn_set = true;
                        if a > 0.6 && dist < 120.0 {
                            self.next_turn = if ang > 0.0 { 1 } else { 2 };
                        }
                    }
                } else if !turn_set && self.nodes[n as usize].edges.len() > 2 {
                    turn_set = true;
                    self.next_turn = 3;
                }
            } else {
                // end of the plan: dead end or waiting for a direction → stop before the node
                let d = (dist - self.r_end(de) - 3.0).max(0.0);
                v_cap = v_cap.min((2.0 * 2.2 * d).sqrt());
                stop_min = stop_min.min(d);
                if d < 0.6 {
                    v_cap = 0.0;
                    if dead_end && i == start_i && self.v.abs() < 0.3 && self.mode == Mode::Drive {
                        do_kturn = true;
                    }
                    if self.need_dir && !self.need_dir_sent && self.v.abs() < 0.3 && self.mode == Mode::Drive {
                        self.need_dir_sent = true;
                        self.ev(EV_NEED_DIR, 0.0, 0.0, 0.0);
                    }
                }
            }
        }

        if do_kturn {
            self.start_kturn();
            return;
        }

        // --- 4. traffic ahead (path-based corridor test)
        let mut lead_cap = 1e9f32;
        let mut near = false;
        for n in &self.npcs {
            let (rx, rz) = (n.p.x - self.x, n.p.z - self.z);
            let d2 = rx * rx + rz * rz;
            if d2 > 55.0 * 55.0 {
                continue;
            }
            let d = d2.sqrt();
            let f = rx * fwd.0 + rz * fwd.1;
            if f < 0.5 {
                continue;
            }
            // a car going my way that I am already ahead of (along its heading) waits for me
            if n.p.tx * fwd.0 + n.p.tz * fwd.1 > 0.5 && -(rx * n.p.tx + rz * n.p.tz) > 0.3 * Self::veh_len(n.typ) {
                continue;
            }
            let (pp, ..) = self.walk(&self.plan, &self.offs, 0, self.in_turn, self.s, d);
            let off = ((pp.x - n.p.x).powi(2) + (pp.z - n.p.z).powi(2)).sqrt();
            let half = Self::veh_len(n.typ) * 0.5;
            // a car that is itself waiting for me only matters when my path would really touch it
            let waits_for_me = n.v < 0.2 && (n.bby == -1 || n.bby == 999);
            let reach = if waits_for_me { 0.92 + Self::veh_half_w(n.typ) } else { 1.0 + Self::veh_half_w(n.typ) };
            if off < reach {
                let along = (n.p.tx * fwd.0 + n.p.tz * fwd.1).max(0.0) * n.v;
                let gap = d - half - 2.2 - 3.0;
                lead_cap = lead_cap.min((2.0 * 2.4 * gap.max(0.0)).sqrt() + along * 0.9);
                if gap < 0.3 {
                    lead_cap = lead_cap.min(along * 0.5);
                }
                near = true;
            }
        }
        let _ = near;
        // people crossing (or standing in the road) on my path
        for p in &self.peds {
            if p.mode != 2 && !(p.stop > 0.0) {
                continue;
            }
            let (rx, rz) = (p.x - self.x, p.z - self.z);
            let d2 = rx * rx + rz * rz;
            if d2 > 40.0 * 40.0 || rx * fwd.0 + rz * fwd.1 < 0.5 {
                continue;
            }
            let d = d2.sqrt();
            let (pp, ..) = self.walk(&self.plan, &self.offs, 0, self.in_turn, self.s, d);
            if (pp.x - p.x).hypot(pp.z - p.z) < 2.6 {
                let gap = d - 2.3 - 2.5;
                lead_cap = lead_cap.min((2.0 * 2.6 * gap.max(0.0)).sqrt());
            }
        }

        // --- 5. desired speed by mode
        let base = self.desired.unwrap_or(limit).min(80.0 * KMH);
        // She unconsciously speeds up on wide roads when relaxed — the coach has to notice.
        if self.mode == Mode::Drive && self.edges[cur.e as usize].klass <= 1 && self.stress < 0.45 {
            self.creep = (self.creep + dt * 0.22).min(16.0 * KMH);
        } else {
            self.creep = (self.creep - dt * 0.5).max(0.0);
        }
        let mut target = match self.mode {
            Mode::Parked | Mode::Hold | Mode::Crashed => 0.0,
            Mode::Drive => base + self.creep,
            Mode::PullOver => base.min(4.5),
            Mode::Reverse => -1.9,
        };
        if self.mode == Mode::Drive || self.mode == Mode::PullOver {
            target = target.min(v_cap).min(lead_cap);
            if self.uturn {
                target = target.min(2.4);
            }
        }
        // pull over: drift to the kerb, then stop
        let ed_w = self.edges[cur.e as usize].width;
        let bias_goal = if self.mode == Mode::PullOver { (ed_w * 0.5 - 1.25 - self.offs[0]).max(0.0) } else { 0.0 };
        let db = (bias_goal - self.off_bias).clamp(-0.9 * dt, 0.9 * dt);
        if self.mode == Mode::PullOver || self.v.abs() > 0.5 {
            self.off_bias += db * (self.v.abs().min(4.0) / 4.0).max(0.25);
        }
        if self.mode == Mode::PullOver && (bias_goal - self.off_bias).abs() < 0.25 {
            target = 0.0;
            if self.v.abs() < 0.15 {
                self.mode = Mode::Parked;
                self.signal_manual = Some(3);
            }
        }
        // destination handling
        if let Some((dx, dz)) = self.dest {
            let d = ((dx - self.x).powi(2) + (dz - self.z).powi(2)).sqrt();
            if !self.arrived {
                if self.navigating && d < 42.0 && self.mode == Mode::Drive && self.plan[0].e == self.dest_edge {
                    self.mode = Mode::PullOver;
                    self.signal_manual = Some(1);
                }
                if d < 45.0 && self.v.abs() < 0.4 && self.mode != Mode::Crashed {
                    self.arrived = true;
                    self.navigating = false;
                    self.ev(EV_ARRIVED, 0.0, 0.0, 0.0);
                    // the bonus needs some driving since the destination was set: re-selecting the POI the car is
                    // already parked at would otherwise pay it again and again
                    if self.odo - self.dest_odo > 25.0 {
                        self.add_score(500.0, 1.0);
                    }
                    self.stress = (self.stress - 0.3).max(0.0);
                }
            }
        }
        // reverse
        if self.mode == Mode::Reverse {
            self.reverse_left -= (-self.v).max(0.0) * dt;
            if self.reverse_left <= 0.0 {
                self.mode = Mode::Hold;
            }
        }

        // --- 6. longitudinal dynamics
        let react = 1.6 - self.stress * 0.5;
        let mut a = ((target - self.v) * react).clamp(-3.4, 2.1 + self.stress);
        if target < self.v - 3.0 {
            a = a.min(-((self.v - target) * 1.1).min(6.5));
        }
        if (self.mode == Mode::Drive || self.mode == Mode::PullOver) && stop_min < 1e8 && self.v > 0.0 {
            // brake as hard as physically needed for the stop line instead of trailing the speed profile
            let need = self.v * self.v / (2.0 * stop_min.max(0.4));
            if need > 1.3 {
                a = a.min(-need.min(7.5));
            }
            if stop_min < 0.6 {
                a = a.min(-3.0);
            }
        }
        if self.kturn > 0.0 {
            a = a.min(-4.0);
        }
        if self.brake > 1.5 {
            // emergency stop latch
            a = -8.5;
            if self.v < 0.2 {
                self.brake = 0.0;
            }
        }
        if self.ov_brake > 0.05 {
            a = a.min(-7.5 * self.ov_brake);
        }
        if self.mode == Mode::Reverse {
            a = ((target - self.v) * 1.5).clamp(-1.5, 3.0);
            if self.ov_brake > 0.05 {
                // handbrake while reversing: decelerate towards standstill whichever way the car is rolling
                let b = 7.5 * self.ov_brake;
                a = (-self.v / dt).clamp(-b, b);
            }
        }
        let v0 = self.v;
        self.v += a * dt;
        if self.mode != Mode::Reverse && self.v < 0.0 {
            self.v = (self.v + 4.0 * dt).min(0.0);
            if v0 >= 0.0 {
                self.v = 0.0;
            }
        }
        if target == 0.0 && self.v.abs() < 0.08 {
            self.v = 0.0;
        }
        let real_a = (self.v - v0) / dt;
        self.accel += (real_a - self.accel) * (dt * 6.0).min(1.0);
        self.throttle = (real_a / 2.5).clamp(0.0, 1.0);
        if self.brake <= 1.5 {
            self.brake = (-real_a / 6.0).clamp(0.0, 1.0);
        }

        // --- 7. steering (pure pursuit on the lane centre line)
        let ld = (3.6 + self.v.abs() * 0.85).clamp(4.2, 17.0);
        let mut offs = self.offs.clone();
        offs[0] += self.off_bias;
        if offs.len() > 1 && self.mode == Mode::PullOver {
            offs[1] += self.off_bias;
        }
        let (tp, ..) = self.walk(&self.plan, &offs, 0, self.in_turn, self.s, ld);
        let (rx, rz) = (tp.x - self.x, tp.z - self.z);
        let left = (-self.psi.cos(), -self.psi.sin());
        let lx = rx * left.0 + rz * left.1;
        let lf = rx * fwd.0 + rz * fwd.1;
        let d2 = (rx * rx + rz * rz).max(1.0);
        let mut want = (WHEELBASE * 2.0 * lx / d2).atan();
        if lf < 0.0 {
            want = if lx >= 0.0 { MAX_STEER } else { -MAX_STEER };
        }
        want += self.stress * 0.035 * (self.time * 2.3).sin() + 0.006 * (self.time * 0.83).sin();
        if self.mode == Mode::Reverse {
            want = 0.0;
        }
        if let Some(s) = self.ov_steer {
            want = -s * 0.5;
            if self.ov_time == 0.0 {
                self.ev(EV_OVERRIDE, 1.0, 0.0, 0.0);
                self.add_score(-15.0, 8.0);
            }
            self.ov_time += dt;
            self.stress = (self.stress + dt * 0.08).min(1.0);
        } else {
            self.ov_time = 0.0;
        }
        let rate = if self.ov_steer.is_some() { 1.6 } else { 0.95 - self.stress * 0.25 };
        want = want.clamp(-MAX_STEER, MAX_STEER);
        self.delta += (want - self.delta).clamp(-rate * dt, rate * dt);

        // --- 8. integrate pose
        let yaw_rate = -(self.v / WHEELBASE) * self.delta.tan();
        self.psi = wrap_pi(self.psi + yaw_rate * dt);
        self.x += self.v * self.psi.sin() * dt;
        self.z += -self.v * self.psi.cos() * dt;
        let lat_acc = self.v * yaw_rate;
        self.pitch += ((-self.accel * 0.011) - self.pitch) * (dt * 5.0).min(1.0);
        self.roll += ((-lat_acc * 0.012) - self.roll) * (dt * 5.0).min(1.0); // body leans out of the turn
        self.wheel_spin = (self.wheel_spin + self.v * dt / 0.339) % (2.0 * PI);
        let moved = self.v.abs() * dt;
        self.odo += moved;
        self.clean_odo += moved;
        if self.clean_odo > 100.0 {
            self.clean_odo -= 100.0;
            self.add_score(10.0, 0.0);
        }

        // --- 9. collisions
        self.col_cd = (self.col_cd - dt).max(0.0);
        self.miss_cd = (self.miss_cd - dt).max(0.0);
        self.wrong_cd = (self.wrong_cd - dt).max(0.0);
        let fwd = (self.psi.sin(), -self.psi.cos());
        for k in [-1.38f32, 0.0, 1.38] {
            let (cx, cz) = (self.x + fwd.0 * k, self.z + fwd.1 * k);
            if let Some((px, pz)) = self.collide_buildings(cx, cz, 0.9) {
                self.x += px;
                self.z += pz;
                let pl = (px * px + pz * pz).sqrt().max(1e-5);
                let vn = -(self.v * (fwd.0 * px + fwd.1 * pz) / pl);
                if vn > 0.3 {
                    self.crash(self.v.abs(), 0.0);
                }
            }
        }
        // Player vs NPC: solid bodies. Every overlap pushes the player car out (NPCs are on rails and never move
        // into the player, see step_npcs); a hit at speed is a crash and the other car stops for a while.
        let me = self.player_cap();
        let mut near_miss = false;
        let mut worst: Option<(usize, f32, f32, f32)> = None;
        for i in 0..self.npcs.len() {
            let n = &self.npcs[i];
            let (rx, rz) = (n.p.x - self.x, n.p.z - self.z);
            if rx * rx + rz * rz > 16.0 * 16.0 || n.fly.map_or(false, |f| f.y > 0.6) {
                continue;
            }
            let o = Self::npc_cap(n);
            let (d, ca, cb) = cap_closest(me, o);
            let gap = d - me.r - o.r;
            if gap < 0.0 {
                // push the player out along the contact normal
                let (mut nx, mut nz) = (ca.0 - cb.0, ca.1 - cb.1);
                let l = (nx * nx + nz * nz).sqrt();
                if l > 1e-4 {
                    nx /= l;
                    nz /= l;
                } else {
                    let l2 = (me.x - o.x).hypot(me.z - o.z).max(1e-4);
                    nx = (me.x - o.x) / l2;
                    nz = (me.z - o.z) / l2;
                }
                self.x += nx * (-gap + 0.005);
                self.z += nz * (-gap + 0.005);
                let n = &self.npcs[i];
                let rel = ((self.v * fwd.0 - n.v * n.p.tx).powi(2) + (self.v * fwd.1 - n.v * n.p.tz).powi(2)).sqrt();
                // only the closing part of the player's own speed matters for the bounce
                let vn = self.v * (fwd.0 * nx + fwd.1 * nz);
                if vn < 0.0 {
                    if worst.map_or(true, |w| rel > w.1) {
                        worst = Some((i, rel, nx, nz));
                    }
                    if self.v.abs() < 1.2 {
                        self.v = 0.0;
                    }
                }
            } else {
                let rel = ((self.v * fwd.0 - n.v * n.p.tx).powi(2) + (self.v * fwd.1 - n.v * n.p.tz).powi(2)).sqrt();
                if gap < 0.55 && rel > 4.0 && self.miss_cd <= 0.0 && self.col_cd <= 0.0 {
                    near_miss = true;
                }
            }
        }
        if near_miss && worst.is_none() {
            self.miss_cd = 5.0;
            self.ev(EV_NEAR_MISS, 0.0, 0.0, 0.0);
            self.add_score(-30.0, 3.0);
            self.stress = (self.stress + 0.15).min(1.0);
        }
        if let Some((i, rel, nx, nz)) = worst {
            if rel > 3.0 {
                // a real hit sends the other car flying: away from the player car and along its travel
                let sv = if self.v >= 0.0 { 1.0 } else { -1.0 };
                let (mut dx, mut dz) = (fwd.0 * sv * 0.55 - nx * 0.45, fwd.1 * sv * 0.55 - nz * 0.45);
                let dl = (dx * dx + dz * dz).sqrt().max(1e-4);
                dx /= dl;
                dz /= dl;
                let (r1, r2, r3) = (self.rng.f(), self.rng.f(), self.rng.f());
                self.launch(i, dx * (rel * 1.15 + 2.0), 2.5 + rel * 0.45, dz * (rel * 1.15 + 2.0), r1, r2, r3);
                self.crash(rel, 1.0);
            } else if rel > 1.2 {
                let n = &mut self.npcs[i];
                n.v = 0.0;
                n.blocked = 0.0;
                n.ghost = 4.0; // shaken: stays put for a few seconds (no longer passes through anything)
                self.crash(rel, 1.0);
            } else {
                self.crash(rel, 1.0);
            }
        }

        // Player vs pedestrians: the person is pushed aside (never run over) and startled; at speed it is a crash.
        let me = self.player_cap();
        let mut hit_ped = 0.0f32;
        for k in 0..self.peds.len() {
            let p = &self.peds[k];
            if (p.x - self.x).powi(2) + (p.z - self.z).powi(2) > 36.0 {
                continue;
            }
            let pc = Cap { x: p.x, z: p.z, tx: p.tx, tz: p.tz, h: 0.0, r: 0.32 };
            let (d, ca, cb) = cap_closest(me, pc);
            let gap = d - me.r - pc.r;
            if gap >= 0.0 && gap < 0.9 && self.v.abs() > 0.3 {
                // a car creeping up: step out of its way
                let (mut nx, mut nz) = (cb.0 - ca.0, cb.1 - ca.1);
                let l = (nx * nx + nz * nz).sqrt().max(1e-4);
                nx /= l;
                nz /= l;
                let p = &mut self.peds[k];
                let st = (0.9 - gap).min(2.2 * dt);
                p.x += nx * st;
                p.z += nz * st;
                p.stop = p.stop.max(1.2);
                p.tx = -nx;
                p.tz = -nz;
                continue;
            }
            if gap < 0.0 {
                let (mut nx, mut nz) = (cb.0 - ca.0, cb.1 - ca.1);
                let l = (nx * nx + nz * nz).sqrt();
                if l > 1e-4 { nx /= l; nz /= l; } else { nx = fwd.1; nz = -fwd.0; }
                let moving = self.v.abs() > 0.3;
                let p = &mut self.peds[k];
                p.x += nx * (-gap + 0.05);
                p.z += nz * (-gap + 0.05);
                if moving {
                    if p.stop <= 0.0 {
                        hit_ped = hit_ped.max(self.v.abs());
                    }
                    p.stop = 3.5;
                    p.tx = -nx;
                    p.tz = -nz;
                }
            }
        }
        if hit_ped > 2.2 {
            self.crash(hit_ped, 2.0);
            if self.v.abs() > 0.5 {
                self.v = 0.0;
            }
        }

        // --- 10. indicators, stress, bookkeeping
        self.signal = match self.signal_manual {
            Some(s) => s,
            None => {
                if self.next_turn == 1 && self.isect_dist < 38.0 || (self.in_turn && self.delta > 0.15) {
                    1
                } else if self.next_turn == 2 && self.isect_dist < 38.0 || (self.in_turn && self.delta < -0.15) {
                    2
                } else {
                    0
                }
            }
        };
        self.horn = (self.horn - dt).max(0.0);
        let over = self.v - limit;
        if over > 10.0 * KMH {
            self.speed_t += dt;
            self.stress = (self.stress + dt * 0.01).min(1.0);
        } else {
            self.speed_t = 0.0;
        }
        self.speed_cd = (self.speed_cd - dt).max(0.0);
        if self.speed_t > 2.0 && self.speed_cd <= 0.0 {
            self.speed_cd = 9.0;
            self.ev(EV_SPEEDING, self.v * 3.6, limit * 3.6, 0.0);
            self.add_score(-40.0, 4.0);
            self.clean_odo = 0.0;
        }
        self.stress = (self.stress - dt * 0.022).max(0.0);
        let moving = self.v.abs() > 0.3;
        if self.was_moving && !moving {
            self.ev(EV_STOPPED, 0.0, 0.0, 0.0);
        }
        self.was_moving = moving;
        if !moving && (self.mode == Mode::Parked || self.mode == Mode::Hold || self.mode == Mode::Crashed || self.need_dir) {
            self.idle_t += dt;
            if self.idle_t > 14.0 + self.stalled_sent * 30.0 {
                self.stalled_sent += 1.0;
                self.ev(EV_STALLED, 0.0, 0.0, 0.0);
            }
        } else {
            self.idle_t = 0.0;
            self.stalled_sent = 0.0;
        }
    }

    fn crash(&mut self, speed: f32, with: f32) {
        if speed > 1.2 && self.col_cd <= 0.0 {
            let sev = (speed / 14.0).clamp(0.05, 1.0);
            self.col_cd = 1.5;
            self.ev(EV_COLLISION, sev, with, 0.0);
            self.add_score(-(100.0 + 300.0 * sev), 5.0);
            self.stress = (self.stress + 0.3 + sev * 0.4).min(1.0);
            self.mode = Mode::Crashed;
            self.clean_odo = 0.0;
            self.pitch += 0.04 * sev;
            self.v *= -0.15;
        } else if speed > 0.3 {
            self.v *= 0.9;
        }
    }

    /// Returns the push-out vector if a circle overlaps an active building footprint.
    fn collide_buildings(&self, cx: f32, cz: f32, r: f32) -> Option<(f32, f32)> {
        let c = self.cell(cx, cz)?;
        let mut out: Option<(f32, f32)> = None;
        for &pi in &self.grid[c] {
            let p = &self.polys[pi as usize];
            if !p.active || cx < p.bb[0] - r || cx > p.bb[2] + r || cz < p.bb[1] - r || cz > p.bb[3] + r {
                continue;
            }
            let mut best = (0.0, 0.0, 1e18f32);
            let mut j = p.ps + p.pc - 1;
            for i in p.ps..p.ps + p.pc {
                let (qx, qz, _, d2) = seg_closest(cx, cz, self.cpts[j], self.cpts[i]);
                if d2 < best.2 {
                    best = (qx, qz, d2);
                }
                j = i;
            }
            let d = best.2.sqrt();
            let inside = self.in_poly(pi as usize, cx, cz);
            if inside {
                let (nx, nz) = if d > 1e-4 { ((best.0 - cx) / d, (best.1 - cz) / d) } else { (1.0, 0.0) };
                out = Some((nx * (d + r), nz * (d + r)));
            } else if d < r {
                let (nx, nz) = ((cx - best.0) / d.max(1e-4), (cz - best.1) / d.max(1e-4));
                out = Some((nx * (r - d), nz * (r - d)));
            }
            if out.is_some() {
                break;
            }
        }
        out
    }

    // ---------------------------------------------------------------- NPC traffic
    /// Bumper-to-bumper length of each NPC kind (matches the npc_<kind>.umsh models; the sim position is
    /// the centre of this length).
    pub fn veh_len(t: u32) -> f32 {
        [4.61, 3.41, 4.61, 11.06, 5.0, 7.41, 8.2, 11.95, 4.91, 6.01, 5.63][(t as usize).min(NPC_TYPES - 1)]
    }

    /// Half of the body width (without mirrors), used as the collision radius.
    pub fn veh_half_w(t: u32) -> f32 {
        [0.9, 0.74, 0.9, 1.25, 0.93, 1.13, 1.12, 1.25, 0.9, 0.96, 1.03][(t as usize).min(NPC_TYPES - 1)]
    }

    fn npc_cap(n: &Npc) -> Cap {
        let r = Self::veh_half_w(n.typ);
        Cap { x: n.p.x, z: n.p.z, tx: n.p.tx, tz: n.p.tz, h: (Self::veh_len(n.typ) * 0.5 - r).max(0.0), r }
    }

    /// The player car's footprint (4.60 m x 1.84 m).
    fn player_cap(&self) -> Cap {
        Cap { x: self.x, z: self.z, tx: self.psi.sin(), tz: -self.psi.cos(), h: 1.38, r: 0.92 }
    }

    /// Deepest overlap of a capsule with every other vehicle (NPC `skip` excluded) and the player car.
    /// Returns (depth, blocker: -1 = player / j = NPC, blocker centre).
    fn overlap_at(&self, c: Cap, skip: usize) -> (f32, i32, (f32, f32)) {
        let mut pen = (cap_pen(c, self.player_cap()), -1, (self.x, self.z));
        for (j, o) in self.npcs.iter().enumerate() {
            if j != skip {
                let q = cap_pen(c, Self::npc_cap(o));
                if q > pen.0 {
                    pen = (q, j as i32, (o.p.x, o.p.z));
                }
            }
        }
        pen
    }

    /// Manoeuvre from `src` into `dst`: (0 straight, 1 left, 2 right, 3 U-turn; heading at the end of `src`).
    fn turn_kind(&self, src: DE, dst: DE) -> (u32, (f32, f32)) {
        let pe = self.point(src, self.len(src), 0.0);
        let pn = self.point(dst, 0.0, 0.0);
        let dot = pe.tx * pn.tx + pe.tz * pn.tz;
        let sn = pn.tx * pe.tz - pn.tz * pe.tx;
        let k = if dot > 0.7 { 0 } else if dot < -0.7 { 3 } else if sn > 0.0 { 1 } else { 2 };
        (k, (pe.tx, pe.tz))
    }

    /// Buses and trucks: slower, keep to the bigger roads.
    pub fn veh_big(t: u32) -> bool {
        matches!(t, NPC_BUS | NPC_EVBUS | NPC_TRUCK_M | NPC_TRUCK_L | NPC_FIRETRUCK | NPC_ST162)
    }

    /// Footprints of the player car and NPCs within 8 m of (x, z).
    fn car_caps_near(&self, x: f32, z: f32) -> Vec<Cap> {
        let mut v = vec![];
        if (self.x - x).powi(2) + (self.z - z).powi(2) < 64.0 {
            v.push(self.player_cap());
        }
        for n in &self.npcs {
            if (n.p.x - x).powi(2) + (n.p.z - z).powi(2) < 64.0 {
                v.push(Self::npc_cap(n));
            }
        }
        v
    }

    /// Pavement offset from a road's centre line.
    fn sw_off(&self, e: u32) -> f32 {
        self.edges[e as usize].width * 0.5 + 1.8
    }

    /// The same pavement spot seen from the other travel direction.
    fn rev(&self, de: DE, s: f32, off: f32) -> (DE, f32, f32) {
        (DE { e: de.e, f: !de.f }, self.len(de) - s, -off)
    }

    fn step_peds(&mut self, dt: f32) {
        if self.edges.is_empty() {
            return;
        }
        // spawn on pavements around the player (well out of the way of the car)
        for _ in 0..4 {
            if self.peds.len() >= self.ped_target.min(MAX_PED) {
                break;
            }
            let e = self.near_edges[(self.prng.next() as usize) % self.near_edges.len()];
            let ed = &self.edges[e as usize];
            if ed.klass == 0 || ed.len < 20.0 {
                continue;
            }
            let de = DE { e, f: self.prng.next() & 1 == 0 };
            let (lo, hi) = (self.r_start(de) + 2.0, ed.len - self.r_end(de) - 2.0);
            if hi <= lo {
                continue;
            }
            let s = lo + (hi - lo) * self.prng.f();
            let off = if self.prng.next() & 1 == 0 { 1.0 } else { -1.0 } * self.sw_off(e);
            let p = self.point(de, s, off);
            let d = (p.x - self.x).hypot(p.z - self.z);
            let fw = (self.psi.sin(), -self.psi.cos());
            let ahead = (p.x - self.x) * fw.0 + (p.z - self.z) * fw.1 > 0.0;
            if d > 170.0 || d < 12.0 || (self.odo > 1.0 && ahead && d < 70.0) || self.collide_buildings(p.x, p.z, 0.4).is_some() || self.on_road(p.x, p.z, 0.5) {
                continue;
            }
            let speed = 1.05 + self.prng.f() * 0.5;
            let var = self.prng.next() % 64;
            let ph = self.prng.f() * 6.28;
            self.peds.push(Ped { de, off, s, x: p.x, z: p.z, tx: p.tx, tz: p.tz, v: speed, speed, phase: ph, var, mode: 0, tgt: (p.x, p.z), next: (de, s, off), node: 0, wait: 0.0, stop: 0.0 });
        }
        let mut k = 0;
        while k < self.peds.len() {
            let mut p = self.peds[k].clone();
            if p.stop > 0.0 {
                p.stop -= dt;
                p.v = 0.0;
            } else {
                match p.mode {
                    0 => self.ped_walk(&mut p, dt),
                    1 => {
                        p.v = 0.0;
                        p.wait += dt;
                        let (wx, wz) = (p.tgt.0 - p.x, p.tgt.1 - p.z);
                        let l = wx.hypot(wz).max(1e-3);
                        p.tx = wx / l;
                        p.tz = wz / l;
                        if self.ped_light(p.node, p.tx, p.tz) == 1 {
                            p.mode = 2;
                            p.wait = 0.0;
                        } else if p.wait > 60.0 {
                            let r = self.rev(p.de, p.s, p.off);
                            p.de = r.0; p.s = r.1; p.off = r.2;
                            p.mode = 0;
                        }
                    }
                    _ => {
                        // straight walk to tgt (crossing: hurry on a flashing light)
                        let fl = p.mode == 2 && self.ped_light(p.node, p.tx, p.tz) != 1;
                        p.v = p.speed * if fl { 1.6 } else { 1.0 };
                        let (wx, wz) = (p.tgt.0 - p.x, p.tgt.1 - p.z);
                        let l = wx.hypot(wz);
                        if l < 0.25 {
                            p.de = p.next.0; p.s = p.next.1; p.off = p.next.2;
                            p.mode = 0;
                        } else {
                            p.tx = wx / l;
                            p.tz = wz / l;
                            // a car standing on the crossing: walk round it (slide along its side)
                            let (mut dx, mut dz) = (p.tx, p.tz);
                            for c in self.car_caps_near(p.x, p.z) {
                                let (d, ca, _) = cap_closest(c, Cap { x: p.x + dx * 0.4, z: p.z + dz * 0.4, tx: 1.0, tz: 0.0, h: 0.0, r: 0.3 });
                                if d - c.r - 0.3 < 0.15 {
                                    let (mut nx, mut nz) = (p.x - ca.0, p.z - ca.1);
                                    let nl = nx.hypot(nz).max(1e-4);
                                    nx /= nl;
                                    nz /= nl;
                                    let dn = dx * nx + dz * nz;
                                    if dn < 0.0 {
                                        dx -= dn * nx;
                                        dz -= dn * nz;
                                        // pick a way round even when heading straight at it
                                        if dx.hypot(dz) < 0.3 {
                                            dx = -nz;
                                            dz = nx;
                                        }
                                        let dl = dx.hypot(dz).max(1e-4);
                                        dx /= dl;
                                        dz /= dl;
                                    }
                                }
                            }
                            let st = (p.v * dt).min(l);
                            p.x += dx * st;
                            p.z += dz * st;
                            // boxed in short of the kerb (a car parked across the crossing): step up onto it
                            let nl = (p.tgt.0 - p.x).hypot(p.tgt.1 - p.z);
                            p.wait = if nl > l - 0.3 * st { p.wait + dt } else { 0.0 };
                            if (p.wait > 2.5 && nl < 3.0) || p.wait > 8.0 {
                                p.x = p.tgt.0;
                                p.z = p.tgt.1;
                            }
                        }
                    }
                }
            }
            p.phase = (p.phase + p.v * dt * 3.3) % (2.0 * PI);
            let d = (p.x - self.x).hypot(p.z - self.z);
            if d > 230.0 {
                self.peds.swap_remove(k);
            } else {
                self.peds[k] = p;
                k += 1;
            }
        }
        while self.peds.len() > self.ped_target.min(MAX_PED) {
            let far = (0..self.peds.len()).max_by(|&a, &b| {
                let d = |p: &Ped| (p.x - self.x).powi(2) + (p.z - self.z).powi(2);
                d(&self.peds[a]).partial_cmp(&d(&self.peds[b])).unwrap_or(core::cmp::Ordering::Equal)
            });
            self.peds.swap_remove(far.unwrap_or(0));
        }
        self.ped_out.clear();
        for p in &self.peds {
            self.ped_out.extend_from_slice(&[p.x, p.z, p.tx, p.tz, p.phase, p.v, p.var as f32, p.mode as f32 + if p.stop > 0.0 { 10.0 } else { 0.0 }]);
        }
    }

    /// Along the pavement; at the end of the block cross at a signal, round the corner, or turn back.
    fn ped_walk(&mut self, p: &mut Ped, dt: f32) {
        p.v = p.speed;
        p.s += p.v * dt;
        let q = self.point(p.de, p.s, p.off);
        if self.collide_buildings(q.x, q.z, 0.3).is_some() || self.on_road(q.x, q.z, 0.3) {
            let r = self.rev(p.de, p.s - p.v * dt, p.off);
            p.de = r.0; p.s = r.1; p.off = r.2;
            return;
        }
        p.x = q.x;
        p.z = q.z;
        p.tx = q.tx;
        p.tz = q.tz;
        let end = self.len(p.de) - self.r_end(p.de) - 1.0;
        if p.s < end {
            return;
        }
        let en = self.end_node(p.de);
        let node_sig = self.nodes[en as usize].signal;
        let o = self.point(p.de, p.s, -p.off);
        if node_sig && self.prng.f() < 0.45 && !self.on_road(o.x, o.z, 0.3) && self.collide_buildings(o.x, o.z, 0.3).is_none() {
            // cross this road on the crosswalk, then walk back along the other pavement
            p.tgt = (o.x, o.z);
            p.next = (DE { e: p.de.e, f: !p.de.f }, self.len(p.de) - p.s, p.off);
            p.node = en;
            p.wait = 0.0;
            p.mode = 1;
            return;
        }
        // round the corner onto the nearest pavement of another road
        let mut best: Option<(f32, (f32, f32), (DE, f32, f32))> = None;
        for &e2 in &self.nodes[en as usize].edges {
            if e2 == p.de.e || self.edges[e2 as usize].klass == 0 {
                continue;
            }
            let de2 = DE { e: e2, f: self.edges[e2 as usize].a == en };
            let s2 = (self.r_start(de2) + 1.0).min(self.len(de2) * 0.5);
            for sg in [1.0f32, -1.0] {
                let off2 = sg * self.sw_off(e2);
                let q = self.point(de2, s2, off2);
                let d = (q.x - p.x).hypot(q.z - p.z);
                if best.map_or(true, |b| d < b.0) && self.collide_buildings(q.x, q.z, 0.3).is_none() && !self.on_road(q.x, q.z, 0.3) {
                    best = Some((d, (q.x, q.z), (de2, s2, off2)));
                }
            }
        }
        match best {
            Some((d, tgt, nx)) if d < 30.0 && self.prng.f() < 0.85 => {
                p.tgt = tgt;
                p.next = nx;
                p.mode = 3;
                p.wait = 0.0;
            }
            _ => {
                let r = self.rev(p.de, p.s, p.off);
                p.de = r.0; p.s = r.1; p.off = r.2;
            }
        }
    }

    /// Debug / tests: knock the NPC nearest the player loose as if hit at `speed` m/s from the player's side.
    /// Returns its index, or -1 when there is no car within 60 m.
    pub fn debug_knock(&mut self, speed: f32) -> i32 {
        let k = (0..self.npcs.len()).min_by(|&a, &b| {
            let d = |n: &Npc| (n.p.x - self.x).powi(2) + (n.p.z - self.z).powi(2);
            d(&self.npcs[a]).partial_cmp(&d(&self.npcs[b])).unwrap_or(core::cmp::Ordering::Equal)
        });
        let Some(k) = k else { return -1 };
        let n = &self.npcs[k];
        let (dx, dz) = (n.p.x - self.x, n.p.z - self.z);
        let d = (dx * dx + dz * dz).sqrt();
        if d > 60.0 {
            return -1;
        }
        let (r1, r2, r3) = (self.rng.f(), self.rng.f(), self.rng.f());
        self.launch(k, dx / d.max(1e-3) * (speed * 1.15 + 2.0), 2.5 + speed * 0.45, dz / d.max(1e-3) * (speed * 1.15 + 2.0), r1, r2, r3);
        k as i32
    }

    /// Cars currently loose (flying or wrecked).
    pub fn flying_count(&self) -> usize {
        self.npcs.iter().filter(|n| n.fly.is_some()).count()
    }

    /// Knocks NPC `i` loose with velocity (vx, vy, vz); r1..r3 in [0,1) pick the spin. Heavy vehicles barely move.
    fn launch(&mut self, i: usize, vx: f32, vy: f32, vz: f32, r1: f32, r2: f32, r3: f32) {
        let n = &mut self.npcs[i];
        let m = match n.typ {
            NPC_KEI => 1.25,
            t if Self::veh_big(t) => 0.3,
            _ => 1.0,
        };
        let sp = (vx * vx + vz * vz).sqrt() * m;
        let mut f = n.fly.unwrap_or(Fly { yaw: n.p.tx.atan2(-n.p.tz), ..Default::default() });
        f.vx = f.vx * 0.3 + vx * m + n.v * n.p.tx;
        f.vz = f.vz * 0.3 + vz * m + n.v * n.p.tz;
        f.vy = (f.vy.max(0.0) + vy * m).min(14.0);
        f.wy += (r1 - 0.5) * 2.0 * (0.8 + sp * 0.18);
        f.wr += (r2 - 0.5) * 2.0 * (1.0 + sp * 0.35);
        f.wp += (r3 - 0.5) * 2.0 * (0.4 + sp * 0.15);
        f.rest = 0.0;
        n.fly = Some(f);
        n.v = 0.0;
        n.braking = false;
        n.ghost = 0.0;
    }

    /// One step of a loose NPC: gravity, bouncing on the ground, friction, walls; it knocks other cars loose too.
    fn step_fly(&mut self, i: usize, dt: f32) {
        let mut n = self.npcs[i].clone();
        let mut f = n.fly.unwrap();
        let h = fly_h(n.typ);
        let (hw, hl) = (Self::veh_half_w(n.typ), Self::veh_len(n.typ) * 0.5);
        f.vy -= 9.8 * dt;
        n.p.x += f.vx * dt;
        n.p.z += f.vz * dt;
        f.y += f.vy * dt;
        f.yaw += f.wy * dt;
        f.pitch += f.wp * dt;
        f.roll += f.wr * dt;
        // lowest point of the box (half extents hw, h, hl about the centre) against the ground
        let (ax, ay, az) = fly_axes(&f);
        let low = f.y + h - (ay[1].abs() * h + ax[1].abs() * hw + az[1].abs() * hl);
        let hsp = (f.vx * f.vx + f.vz * f.vz).sqrt();
        if low < 0.0 {
            f.y -= low;
            if f.vy < 0.0 {
                let hit = -f.vy;
                f.vy = if hit > 1.5 { hit * 0.32 } else { 0.0 };
                let k = if hit > 1.5 { 0.72 } else { 1.0 };
                f.vx *= k;
                f.vz *= k;
                f.wy *= 0.7;
                f.wr *= 0.55;
                f.wp *= 0.55;
            }
            // sliding friction, and once slow, settle into the nearest stable pose
            let slow = (1.0 - 5.0 * dt / hsp.max(0.05)).max(0.0);
            f.vx *= slow;
            f.vz *= slow;
            if f.vy.abs() < 0.5 {
                let k = (4.0 * dt).min(1.0);
                f.wr *= 1.0 - k;
                f.wp *= 1.0 - k;
                f.wy *= 1.0 - k;
                f.roll += (snap_to(f.roll, PI * 0.5) - f.roll) * k;
                f.pitch += (snap_to(f.pitch, PI) - f.pitch) * k;
            }
        }
        if let Some((px, pz)) = self.collide_buildings(n.p.x, n.p.z, hw.min(1.2)) {
            n.p.x += px;
            n.p.z += pz;
            let pl = (px * px + pz * pz).sqrt().max(1e-5);
            let (ux, uz) = (px / pl, pz / pl);
            let vn = f.vx * ux + f.vz * uz;
            if vn < 0.0 {
                f.vx -= 1.5 * vn * ux;
                f.vz -= 1.5 * vn * uz;
                f.wy += vn * 0.3;
            }
        }
        f.rest = if hsp < 0.3 && f.vy.abs() < 0.3 && low < 0.05 { f.rest + dt } else { 0.0 };
        n.p.tx = f.yaw.sin();
        n.p.tz = -f.yaw.cos();
        n.fly = Some(f);
        // a car flying into another one knocks that one loose as well
        if hsp > 4.0 && f.y < 2.5 {
            let me = Self::npc_cap(&n);
            for j in 0..self.npcs.len() {
                if j == i || self.npcs[j].fly.is_some() {
                    continue;
                }
                if cap_pen(me, Self::npc_cap(&self.npcs[j])) > 0.0 {
                    let (r1, r2, r3) = (self.rng.f(), self.rng.f(), self.rng.f());
                    self.launch(j, f.vx * 0.55, 1.5 + hsp * 0.25, f.vz * 0.55, r1, r2, r3);
                    n.fly.as_mut().map(|g| {
                        g.vx *= 0.55;
                        g.vz *= 0.55;
                    });
                }
            }
        }
        self.npcs[i] = n;
    }

    fn step_npcs(&mut self, dt: f32) {
        // spawn
        if self.npcs.len() < self.traffic_target && !self.edges.is_empty() {
            for _ in 0..3 {
                let e = self.near_edges[(self.rng.next() as usize) % self.near_edges.len()];
                let ed = &self.edges[e as usize];
                if ed.len < 24.0 || self.narrow(e) {
                    continue;
                }
                let f = if ed.oneway { true } else { self.rng.next() & 1 == 0 };
                let de = DE { e, f };
                if !self.candidates(de).iter().any(|(_, a)| a.abs() < 3.0) {
                    continue; // never start a car on a road with no way on but a U-turn
                }
                let lo = self.r_start(de) + 3.0;
                let hi = ed.len - self.r_end(de) - 6.0;
                if hi <= lo {
                    continue;
                }
                let s = lo + (hi - lo) * self.rng.f();
                let lane = self.rng.next() % self.n_dir(e);
                let off = self.lane_off(e, lane);
                let p = self.point(de, s, off);
                let d = ((p.x - self.x).powi(2) + (p.z - self.z).powi(2)).sqrt();
                let min_d = if self.odo < 1.0 { 45.0 } else { 95.0 };
                if d < min_d || d > 430.0 {
                    continue;
                }
                // once driving, new cars appear behind the player or far away, never popping up in plain view ahead
                let fw = (self.psi.sin(), -self.psi.cos());
                if self.odo >= 1.0 && d < 250.0 && (p.x - self.x) * fw.0 + (p.z - self.z) * fw.1 > -0.3 * d {
                    continue;
                }
                if self.npcs.iter().any(|n| (n.p.x - p.x).powi(2) + (n.p.z - p.z).powi(2) < 15.0 * 15.0) {
                    continue;
                }
                let klass = ed.klass;
                let r = self.rng.f();
                // Umeda mix: many taxis, kei cars and minivans; buses and trucks on the main roads only
                let big = match klass {
                    0 | 1 => [(0.05, NPC_BUS), (0.08, NPC_EVBUS), (0.13, NPC_TRUCK_M), (0.17, NPC_TRUCK_L)],
                    2 => [(0.0, NPC_BUS), (0.02, NPC_EVBUS), (0.05, NPC_TRUCK_M), (0.05, NPC_TRUCK_L)],
                    _ => [(0.0, NPC_BUS), (0.0, NPC_EVBUS), (0.02, NPC_TRUCK_M), (0.02, NPC_TRUCK_L)],
                };
                let r2 = self.rng.f();
                let n_police = self.npcs.iter().filter(|n| n.typ == NPC_POLICE).count();
                let n_fire = self.npcs.iter().filter(|n| matches!(n.typ, NPC_FIRETRUCK | NPC_ST162)).count();
                let r3 = self.rng.f();
                let typ = if klass <= 2 && n_fire < NPC_MAX_FIRE && r3 < 0.012 {
                    if r3 < 0.006 { NPC_FIRETRUCK } else { NPC_ST162 }
                } else if klass <= 2 && n_police < NPC_MAX_POLICE && r3 > 0.97 {
                    NPC_POLICE
                } else if let Some(&(_, t)) = big.iter().find(|(p, _)| r < *p) {
                    t
                } else if r2 < 0.24 {
                    NPC_TAXI
                } else if r2 < 0.42 {
                    NPC_KEI
                } else if r2 < 0.6 {
                    NPC_MINIVAN
                } else {
                    NPC_HYBRID
                };
                const PAL: [[f32; 3]; 10] = [
                    [0.85, 0.85, 0.86],
                    [0.04, 0.04, 0.045],
                    [0.45, 0.46, 0.48],
                    [0.72, 0.73, 0.75],
                    [0.55, 0.03, 0.04],
                    [0.03, 0.09, 0.3],
                    [0.9, 0.88, 0.8],
                    [0.1, 0.2, 0.16],
                    [0.32, 0.2, 0.12],
                    [0.2, 0.42, 0.62],
                ];
                // paint tints (the models' paint is near white; the engine multiplies only `paint` by this)
                let pick = |rng: &mut Rng, c: &[[f32; 3]]| c[(rng.next() as usize) % c.len()];
                let color = match typ {
                    NPC_TAXI => pick(&mut self.rng, &[[0.02, 0.02, 0.025], [0.02, 0.02, 0.025], [0.9, 0.62, 0.05], [0.05, 0.25, 0.12], [0.03, 0.05, 0.14], [0.85, 0.85, 0.86]]),
                    NPC_KEI => pick(&mut self.rng, &[[0.9, 0.9, 0.9], [0.7, 0.72, 0.74], [0.2, 0.3, 0.5], [0.85, 0.78, 0.6], [0.55, 0.7, 0.62], [0.75, 0.45, 0.5], [0.04, 0.04, 0.045]]),
                    NPC_MINIVAN => pick(&mut self.rng, &[[0.88, 0.88, 0.87], [0.88, 0.88, 0.87], [0.04, 0.04, 0.045], [0.04, 0.04, 0.045], [0.6, 0.61, 0.63], [0.3, 0.31, 0.33], [0.05, 0.08, 0.22]]),
                    NPC_BUS => pick(&mut self.rng, &[[1.0, 1.0, 1.0], [0.88, 0.95, 0.88], [0.86, 0.92, 1.0]]),
                    NPC_EVBUS | NPC_POLICE | NPC_FIRETRUCK | NPC_ST162 => [1.0, 1.0, 1.0],
                    NPC_TRUCK_M | NPC_TRUCK_L => pick(&mut self.rng, &[[1.0, 1.0, 1.0], [1.0, 1.0, 1.0], [0.75, 0.77, 0.8], [0.45, 0.62, 0.85], [0.2, 0.42, 0.3], [0.7, 0.1, 0.08]]),
                    _ => PAL[(self.rng.next() % 10) as usize],
                };
                let mut n = Npc {
                    de,
                    next: None,
                    off,
                    noff: 0.0,
                    in_turn: false,
                    s,
                    v: ed.maxspeed * 0.6,
                    factor: 0.78 + self.rng.f() * 0.22,
                    typ,
                    color,
                    ghost: 0.0,
                    blocked: 0.0,
                    bby: -2,
                    braking: false,
                    p,
                    fly: None,
                };
                self.npc_pick_next(&mut n);
                self.npcs.push(n);
                break;
            }
        }
        let fwd = (self.psi.sin(), -self.psi.cos());
        let snapshot: Vec<(f32, f32, f32, f32, f32, f32)> =
            self.npcs.iter().map(|n| (n.p.x, n.p.z, n.p.tx, n.p.tz, n.v, Self::veh_len(n.typ))).collect();
        let held: Vec<(i32, f32)> = self.npcs.iter().map(|n| (n.bby, n.blocked)).collect();
        // does car j (through the cars it is queued behind) wait for car i?
        let waits_on = |j: usize, i: usize| -> bool {
            let mut k = j;
            for _ in 0..5 {
                let Some(&(b, t)) = held.get(k) else { return false };
                if t < 1.5 {
                    return false;
                }
                let nb = if (1000..2000).contains(&b) { b - 1000 } else { b };
                if nb == i as i32 {
                    return true;
                }
                if nb < 0 || nb as usize >= held.len() {
                    return false;
                }
                k = nb as usize;
            }
            false
        };
        // cars inside a junction: (index, source edge, source lane offset, target edge, target lane offset)
        let turning: Vec<(usize, DE, f32, DE, f32)> = self
            .npcs
            .iter()
            .enumerate()
            .filter_map(|(j, n)| if n.in_turn { n.next.map(|nx| (j, n.de, n.off, nx, n.noff)) } else { None })
            .collect();
        // cars on a road (not in a junction): (index, edge, s from its start, lane offset, half length)
        let mut on_road: Vec<(usize, DE, f32, f32, f32)> = self
            .npcs
            .iter()
            .enumerate()
            .filter(|(_, n)| !n.in_turn)
            .map(|(j, n)| (j, n.de, n.s, n.off, Self::veh_len(n.typ) * 0.5))
            .collect();
        if !self.in_turn && !self.plan.is_empty() {
            on_road.push((usize::MAX, self.plan[0], self.s, self.offs.first().copied().unwrap_or(0.0), 2.3));
        }
        let pfwd = (self.psi.sin(), -self.psi.cos());
        let player_turn = if self.in_turn && self.plan.len() >= 2 { Some((self.plan[0], self.plan[1])) } else { None };
        let mut i = 0;
        while i < self.npcs.len() {
            if self.npcs[i].fly.is_some() {
                self.step_fly(i, dt);
                let n = &self.npcs[i];
                let f = n.fly.unwrap();
                let (rx, rz) = (n.p.x - self.x, n.p.z - self.z);
                let d = (rx * rx + rz * rz).sqrt();
                let unseen = d > 60.0 || rx * pfwd.0 + rz * pfwd.1 < -8.0;
                // a wreck is towed away once it has lain still a while (sooner out of sight), or fell off the map
                if f.rest > 25.0 || (f.rest > 6.0 && unseen) || d > 500.0 || f.y < -20.0 {
                    self.npcs.swap_remove(i);
                } else {
                    i += 1;
                }
                continue;
            }
            let mut n = self.npcs[i].clone();
            let ed = &self.edges[n.de.e as usize];
            let mut target = (ed.maxspeed * n.factor).min(if ed.klass >= 3 { 6.5 } else { 13.5 });
            if Self::veh_big(n.typ) {
                target = target.min(10.0);
            }
            let l = ed.len;
            let half = Self::veh_len(n.typ) * 0.5;
            let mut yield_code = -2i32;
            if !n.in_turn {
                let stop_d = l - self.r_end(n.de) - 2.0 - half - n.s;
                let pe = self.point(n.de, l, 0.0);
                let en = self.end_node(n.de);
                let inside = self.nodes[self.start_node(n.de) as usize].signal && self.nodes[self.start_node(n.de) as usize].grp == self.nodes[en as usize].grp;
                let col = if inside { 0 } else { self.light(en, pe.tx, pe.tz) };
                if (col == 3 || (col == 2 && stop_d > n.v * 1.3)) && stop_d > -1.5 {
                    target = target.min((2.0 * 2.6 * stop_d.max(0.0)).sqrt());
                    if stop_d < 0.7 {
                        target = 0.0;
                    }
                }
                // merge: another car is already turning into my lane of the next road from a different approach (or
                // from another lane): wait at the line until it has cleared the junction
                if let Some(nx) = n.next {
                    let node = self.end_node(n.de);
                    let conflict = |src: DE, soff: f32, dst: DE, doff: f32| -> bool {
                        if self.end_node(src) != node {
                            return false;
                        }
                        if src == n.de {
                            // same approach: only a car from another lane cutting into mine
                            return dst == nx && (doff - n.noff).abs() < 2.6 && (n.off - soff).abs() > 0.5;
                        }
                        if dst == nx {
                            return (doff - n.noff).abs() < 2.6;
                        }
                        let (mk, mt) = self.turn_kind(n.de, nx);
                        let (ok, ot) = self.turn_kind(src, dst);
                        // left turns hug the kerb (left-hand traffic): they only meet cars bound for the same road
                        if mk == 1 || ok == 1 {
                            return false;
                        }
                        // two cars going straight from opposite sides pass each other
                        !(mk == 0 && ok == 0 && mt.0 * ot.0 + mt.1 * ot.1 < -0.7)
                    };
                    // a player who has stopped mid-turn is waiting for us: after a few seconds, go first
                    let player_waits = n.blocked > 4.0 && self.v.abs() < 0.5;
                    let for_player = !player_waits && player_turn.map_or(false, |(src, dst)| conflict(src, self.offs.first().copied().unwrap_or(0.0), dst, self.offs.get(1).copied().unwrap_or(0.0)));
                    // (a turning car that is itself held up by this one does not count, or the two would wait for each other)
                    let busy = for_player
                        || turning.iter().any(|&(j, src, soff, dst, doff)| {
                            j != i && !waits_on(j, i) && conflict(src, soff, dst, doff)
                        });
                    let _ = pfwd;
                    // don't block the box: enter only when the exit lane has room for this car
                    let full = n.v < 4.0
                        && on_road.iter().any(|&(j, de, os, ooff, oh)| j != i && de == nx && (ooff - n.noff).abs() < 1.6 && os - oh < 2.0 * half + 2.5);
                    let busy = busy || full;
                    if stop_d < 9.0 && busy {
                        yield_code = if for_player { 999 } else { 2000 };
                        target = target.min((2.0 * 2.6 * stop_d.max(0.0)).sqrt());
                        if stop_d < 0.7 {
                            target = 0.0;
                        }
                    }
                }
                if n.next.is_none() {
                    target = target.min((2.0 * 2.0 * (stop_d - 2.0).max(0.0)).sqrt());
                } else if let Some(nx) = n.next {
                    let pn = self.point(nx, 0.0, 0.0);
                    if pn.tx * pe.tx + pn.tz * pe.tz < 0.8 {
                        target = target.min((4.2f32 * 4.2 + 2.0 * 1.8 * stop_d.max(0.0)).sqrt());
                    }
                }
            } else {
                target = target.min(5.0);
            }
            // vehicles ahead (other NPCs + the player)
            let mut gap_cap = 1e9f32;
            let mut gap_by = -2i32;
            let reach = 9.0 + n.v * 2.2 + half;
            let mut check = |ox: f32, oz: f32, otx: f32, otz: f32, ov: f32, olen: f32, is_player: bool, who: i32| {
                let (rx, rz) = (ox - n.p.x, oz - n.p.z);
                let f = rx * n.p.tx + rz * n.p.tz;
                if f <= 0.2 || f > reach + olen * 0.5 {
                    return;
                }
                // it is behind me along its own heading (side by side in a turn ...): it waits for me, not I for it
                if rx * otx + rz * otz < -0.3 * olen {
                    return;
                }
                let lat = (rx * n.p.tz - rz * n.p.tx).abs();
                let same = otx * n.p.tx + otz * n.p.tz;
                if lat < 1.55 && (is_player || same > -0.2) {
                    let gap = f - half - olen * 0.5 - 2.4;
                    let c = (2.0 * 3.0 * gap.max(0.0)).sqrt() + ov.max(0.0) * same.max(0.0) * 0.8;
                    if c < gap_cap {
                        gap_cap = c;
                        gap_by = who;
                    }
                }
            };
            for (j, o) in snapshot.iter().enumerate() {
                if j != i {
                    check(o.0, o.1, o.2, o.3, o.4, o.5, false, 1000 + j as i32);
                }
            }
            check(self.x, self.z, fwd.0, fwd.1, self.v, 4.6, true, 999);
            for p in &self.peds {
                if p.mode == 2 || p.stop > 0.0 {
                    check(p.x, p.z, 0.0, 0.0, 0.0, 0.8, true, 3000);
                }
            }
            target = target.min(gap_cap);
            n.bby = if gap_cap < 0.5 { gap_by } else { yield_code };
            if n.ghost > 0.0 {
                target = 0.0; // shaken after a collision
            }
            let a = ((target - n.v) * 1.4).clamp(-5.5, 1.7);
            n.braking = a < -0.6 || (target < 0.3 && n.v < 0.3);
            n.v = (n.v + a * dt).max(0.0);
            if n.v < 0.2 && (gap_cap < 0.5 || yield_code == 999) {
                n.blocked += dt;
            } else if n.v > 1.0 {
                n.blocked = 0.0;
            }
            n.ghost = (n.ghost - dt).max(0.0);
            // advance
            let mut alive = true;
            let plan = [n.de, n.next.unwrap_or(n.de)];
            let offs = [n.off, n.noff];
            let plen = if n.next.is_some() { 2 } else { 1 };
            let (p, idx, in_turn, s) = self.walk(&plan[..plen], &offs[..plen], 0, n.in_turn, n.s, n.v * dt);
            // Solid traffic: a step that would push this car into another vehicle (or deeper into one it already
            // touches) is refused, so cars queue or wait instead of driving through each other.
            let mut moved = n.v * dt > 0.0;
            if moved {
                let r = Self::veh_half_w(n.typ);
                let h = (Self::veh_len(n.typ) * 0.5 - r).max(0.0);
                let now = self.overlap_at(Self::npc_cap(&n), i).0;
                let (next, by, bc) = self.overlap_at(Cap { x: p.x, z: p.z, tx: p.tx, tz: p.tz, h, r }, i);
                // Of two touching cars the one in front drives on and the one behind waits (this breaks the
                // mutual wait of two cars merging into one lane); sliding along a car without getting deeper is fine.
                // (an NPC never pushes into the player car). Two cars still waiting on each other: the lower index goes.
                let behind = by >= 0 && (n.p.x - bc.0) * n.p.tx + (n.p.z - bc.1) * n.p.tz > 0.3 * (h + r);
                let mutual = by >= 0 && (by as usize) < self.npcs.len() && self.npcs[by as usize].bby == i as i32 && n.blocked > 1.0 && {
                    // the car already inside the junction clears it first; otherwise the lower index goes
                    let o = &self.npcs[by as usize];
                    if n.in_turn != o.in_turn { n.in_turn } else { (i as i32) < by }
                };
                let deeper = if now > 0.0 { next > now + 1e-4 } else { next > 0.0 };
                if deeper && !((behind || mutual) && next < 0.15) {
                    n.bby = by;
                    moved = false;
                    n.v = 0.0;
                    n.braking = true;
                    n.blocked += dt;
                }
            }
            // A deadlock (two cars nose to nose at a junction, ...) is cleared by removing a stuck car, but
            // only well away from the player so nobody sees it vanish; the spawner replaces it out of sight.
            let pd2 = (n.p.x - self.x).powi(2) + (n.p.z - self.z).powi(2);
            // how visible this car is to the player (smaller = more visible): distance, plus a lot if behind the car
            let vis = |x: f32, z: f32| -> f32 {
                let (rx, rz) = (x - self.x, z - self.z);
                (rx * rx + rz * rz).sqrt() + if rx * pfwd.0 + rz * pfwd.1 < -6.0 { 100.0 } else { 0.0 }
            };
            let my_vis = vis(n.p.x, n.p.z);
            // last resort for a stand-off with the player car (head-on in a single lane ...): the other car gives up
            if n.blocked > 14.0 && pd2 > 70.0 * 70.0 || n.blocked > 25.0 && my_vis > 45.0 || n.blocked > 40.0 && my_vis > 15.0 || n.blocked > 90.0 || n.blocked > 20.0 && (n.bby == -1 || n.bby == 999) {
                alive = false;
            }
            // two cars waiting on each other (directly, or one following the other that waits for it): the less
            // visible one is taken away after a few seconds
            if n.blocked > 6.0 && (0..2).contains(&((n.bby >= 1000) as i32)) {
                let j = if n.bby >= 1000 && n.bby < 2000 { n.bby - 1000 } else { n.bby };
                if j >= 0 && (j as usize) < self.npcs.len() && j as usize != i {
                    let o = &self.npcs[j as usize];
                    let back = o.bby == i as i32 || o.bby == 1000 + i as i32;
                    if back && o.blocked > 6.0 {
                        let ov = vis(o.p.x, o.p.z);
                        if my_vis > ov || (my_vis == ov && i > j as usize) {
                            alive = false;
                        }
                    }
                }
            }
            if !moved {
                // keep the old position / edge
            } else {
            n.p = p;
            n.in_turn = in_turn;
            n.s = s;
            if idx == 1 {
                n.de = plan[1];
                n.off = n.noff;
                self.npc_pick_next(&mut n);
            }
            }
            let parked_end = n.next.is_none() && n.s >= l - self.r_end(n.de) - half - 4.5 && n.v < 0.3;
            if parked_end {
                n.blocked += dt;
            }
            if parked_end && (my_vis > 60.0 || n.blocked > 8.0 || pd2 > 30.0 * 30.0) {
                alive = false; // parked at a dead end: it goes once out of sight (or if it is in the way)
            }
            let d2 = (n.p.x - self.x).powi(2) + (n.p.z - self.z).powi(2);
            if d2 > 500.0 * 500.0 {
                alive = false;
            }
            if alive {
                self.npcs[i] = n;
                i += 1;
            } else {
                self.npcs.swap_remove(i);
            }
        }
        // fewer cars wanted (quality drop ...): take away the least visible ones first, never the car in front
        let fw = (self.psi.sin(), -self.psi.cos());
        while self.npcs.len() > self.traffic_target {
            let (px, pz) = (self.x, self.z);
            let vis = |n: &Npc| {
                let (rx, rz) = (n.p.x - px, n.p.z - pz);
                (rx * rx + rz * rz).sqrt() + if rx * fw.0 + rz * fw.1 < -6.0 { 1000.0 } else { 0.0 }
            };
            let k = (0..self.npcs.len()).max_by(|&a, &b| vis(&self.npcs[a]).partial_cmp(&vis(&self.npcs[b])).unwrap_or(core::cmp::Ordering::Equal)).unwrap_or(0);
            self.npcs.swap_remove(k);
        }
    }

    fn npc_pick_next(&mut self, n: &mut Npc) {
        let c = self.candidates(n.de);
        let mut pool: Vec<(DE, f32)> = c.into_iter().filter(|(_, a)| a.abs() < 3.0).collect();
        if pool.iter().any(|(d, _)| !self.narrow(d.e)) {
            pool.retain(|(d, _)| !self.narrow(d.e));
        }
        // nor into a dead end, where it would have to park (the player turns round there)
        let open = |d: &DE| self.candidates(*d).iter().any(|(_, a)| a.abs() < 3.0);
        if pool.iter().any(|(d, _)| open(d)) {
            pool.retain(|(d, _)| open(d));
        }
        if Self::veh_big(n.typ) {
            let big: Vec<(DE, f32)> = pool.iter().copied().filter(|(d, _)| self.edges[d.e as usize].klass <= 2).collect();
            if !big.is_empty() {
                pool = big;
            }
        }
        if pool.is_empty() {
            n.next = None;
            return;
        }
        let mut total = 0.0;
        let weights: Vec<f32> = pool
            .iter()
            .map(|(d, a)| {
                let k = self.edges[d.e as usize].klass as f32;
                let w = (if a.abs() < 0.5 { 3.0 } else { 1.0 }) * (4.0 - k);
                total += w;
                w
            })
            .collect();
        let mut r = self.rng.f() * total;
        let mut pick = pool[0].0;
        for (k, w) in weights.iter().enumerate() {
            if r < *w {
                pick = pool[k].0;
                break;
            }
            r -= w;
        }
        // keep the lane index (counted from the kerb) through the junction, so the turning paths of cars side by
        // side never cross; a random lane only when there is no current lane to keep
        let nd = self.n_dir(pick.e);
        let cur = (0..self.n_dir(n.de.e)).min_by(|&a, &b| {
            (self.lane_off(n.de.e, a) - n.off).abs().partial_cmp(&(self.lane_off(n.de.e, b) - n.off).abs()).unwrap_or(core::cmp::Ordering::Equal)
        });
        let lane = match cur {
            Some(k) => k.min(nd - 1),
            None => self.rng.next() % nd,
        };
        n.noff = self.lane_off(pick.e, lane);
        n.next = Some(pick);
    }

    pub fn add_signal_prop(&mut self, node: u32, heading: f32) -> u32 {
        let node = node.min(self.nodes.len().saturating_sub(1) as u32);
        self.sig_props.push((node, heading.sin(), -heading.cos()));
        self.signal_states.push(0);
        self.ped_states.push(0);
        (self.sig_props.len() - 1) as u32
    }

    // ---------------------------------------------------------------- outputs
    /// Publishes the state / NPC / signal buffers read by JS (also called after spawn and commands).
    pub fn write_out(&mut self) {
        for i in 0..self.sig_props.len() {
            let (n, tx, tz) = self.sig_props[i];
            self.signal_states[i] = if self.nodes.is_empty() { 0 } else { self.light(n, tx, tz) };
            self.ped_states[i] = if self.nodes.is_empty() { 0 } else { self.ped_light(n, tz, -tx) };
        }
        let s = &mut self.state;
        s[0] = self.x;
        s[1] = self.z;
        s[2] = self.psi;
        s[3] = self.v;
        s[4] = self.delta;
        s[5] = -self.delta * 14.5; // steering-wheel angle (rad, clockwise positive)
        s[6] = self.pitch;
        s[7] = self.roll;
        s[8] = match self.mode {
            Mode::Parked => 0.0,
            Mode::Reverse => 2.0,
            _ => 1.0,
        };
        s[9] = self.signal as f32;
        s[10] = self.plan.first().map(|d| self.edges[d.e as usize].maxspeed * 3.6).unwrap_or(0.0);
        s[11] = self.light_col as f32;
        s[12] = self.light_dist;
        s[13] = self.next_turn as f32;
        s[14] = self.isect_dist;
        if let Some((dx, dz)) = self.dest {
            let (rx, rz) = (dx - self.x, dz - self.z);
            s[15] = (rx * rx + rz * rz).sqrt();
            s[16] = rx.atan2(-rz).to_degrees();
        } else {
            s[15] = -1.0;
            s[16] = 0.0;
        }
        s[17] = self.score;
        s[18] = self.stress;
        s[19] = self.plan.first().map(|d| self.edges[d.e as usize].name as f32).unwrap_or(0.0);
        s[20] = self.throttle;
        s[21] = self.brake.min(1.0);
        s[22] = self.wheel_spin;
        s[23] = if self.lights { 1.0 } else { 0.0 };
        s[24] = self.odo;
        s[25] = self.horn;
        s[26] = if self.navigating { 1.0 } else { 0.0 };
        s[27] = self.look_at as f32;
        s[28] = self.emote as f32;
        s[29] = self.mode as u32 as f32;
        s[30] = self.instr as f32;
        s[31] = if self.need_dir { 1.0 } else { 0.0 };
        s[32] = self.accel;
        s[33] = if self.arrived { 1.0 } else { 0.0 };
        s[34] = self.time;

        self.npc_out.clear();
        self.npc_type_counts = [0; NPC_TYPES];
        for t in 0..NPC_TYPES as u32 {
            for n in &self.npcs {
                if n.typ != t {
                    continue;
                }
                self.npc_type_counts[t as usize] += 1;
                let (tx, tz) = (n.p.tx, n.p.tz);
                let sig = match n.next {
                    Some(nx) if !n.in_turn && self.len(n.de) - n.s < 35.0 => {
                        let pe = self.point(n.de, self.len(n.de), 0.0);
                        let pn = self.point(nx, 0.0, 0.0);
                        let sn = pn.tx * pe.tz - pn.tz * pe.tx;
                        if sn > 0.5 {
                            1.0
                        } else if sn < -0.5 {
                            2.0
                        } else {
                            0.0
                        }
                    }
                    _ => 0.0,
                };
                let m: [f32; 16] = match n.fly {
                    Some(f) => {
                        let (ax, ay, az) = fly_axes(&f);
                        let h = fly_h(n.typ);
                        [ax[0], ax[1], ax[2], 0.0, ay[0], ay[1], ay[2], 0.0, az[0], az[1], az[2], 0.0, n.p.x - ay[0] * h, f.y + h - ay[1] * h, n.p.z - ay[2] * h, 1.0]
                    }
                    None => [tz, 0.0, -tx, 0.0, 0.0, 1.0, 0.0, 0.0, tx, 0.0, tz, 0.0, n.p.x, 0.0, n.p.z, 1.0],
                };
                self.npc_out.extend_from_slice(&m);
                self.npc_out.extend_from_slice(&[
                    n.color[0], n.color[1], n.color[2], NPC_TINT_ALPHA + 0.02 * ((n.braking as u32) + 2 * sig as u32) as f32,
                    if n.braking { 1.0 } else { 0.0 },
                    sig,
                    if n.fly.is_some() { -1.0 } else { n.v }, // -1: knocked loose (a free body, not traffic)
                    t as f32,
                ]);
            }
        }
    }
}

impl World {
    /// Human-readable snapshot for tests and debugging.
    pub fn dbg(&self) -> String {
        let cur = self.plan.first().copied();
        let (len, w, ow, lanes, a, b) = cur
            .map(|d| {
                let e = &self.edges[d.e as usize];
                (e.len, e.width, e.oneway, e.lanes, e.a, e.b)
            })
            .unwrap_or((0.0, 0.0, false, 0, 0, 0));
        format!(
            "mode {:?} v {:.2} pos ({:.1},{:.1}) psi {:.0} plan {:?} in_turn {} s {:.1}/{:.1} w {:.1} oneway {} lanes {} nodes {}-{} need_dir {} light {} ld {:.1} isect {:.1} instr {} uturn {} bias {:.2} nav {} npcs {}",
            self.mode, self.v, self.x, self.z, self.psi.to_degrees(), self.plan, self.in_turn, self.s, len, w, ow, lanes, a, b,
            self.need_dir, self.light_col, self.light_dist, self.isect_dist, self.instr, self.uturn, self.off_bias, self.navigating, self.npcs.len()
        )
    }
    pub fn dbg_near(&self) -> String {
        let mut out = String::new();
        for n in &self.npcs {
            let d = ((n.p.x - self.x).powi(2) + (n.p.z - self.z).powi(2)).sqrt();
            if d < 45.0 {
                out += &format!("[#{} d {:.1} v {:.1} typ {} blocked {:.1} by {} in_turn {} s {:.1} off {:.1} de {:?} next {:?}] ", self.npcs.iter().position(|m| std::ptr::eq(m, n)).unwrap_or(0), d, n.v, n.typ, n.blocked, n.bby, n.in_turn, n.s, n.off, n.de, n.next);
            }
        }
        for p in &self.peds {
            let d = ((p.x - self.x).powi(2) + (p.z - self.z).powi(2)).sqrt();
            if d < 25.0 {
                out += &format!("<ped d {:.1} mode {} stop {:.1} v {:.1} tgt {:.1} wait {:.0}> ", d, p.mode, p.stop, p.v, (p.tgt.0 - p.x).hypot(p.tgt.1 - p.z), p.wait);
            }
        }
        out
    }
}

impl Default for World {
    fn default() -> Self {
        Self::new()
    }
}
