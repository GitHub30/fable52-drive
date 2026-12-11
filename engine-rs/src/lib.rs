//! umeda_sim — simulation core for 「関西人に運転を教える」.
//! Dependency-free Rust compiled to wasm32-unknown-unknown. Owns: road graph, routing, the
//! novice-driver AI, vehicle kinematics, traffic signals, NPC traffic, collisions and scoring.
//! JS only feeds it binary map data + coach commands and reads back flat f32 buffers.
#![allow(static_mut_refs)]
#![allow(clippy::missing_safety_doc)]

mod world;
pub use world::*;

static mut W: Option<World> = None;

fn w() -> &'static mut World {
    unsafe { W.get_or_insert_with(World::new) }
}

#[no_mangle]
pub extern "C" fn alloc(size: usize) -> *mut u8 {
    let mut v = Vec::<u8>::with_capacity(size.max(1));
    let p = v.as_mut_ptr();
    core::mem::forget(v);
    p
}

#[no_mangle]
pub unsafe extern "C" fn dealloc(ptr: *mut u8, size: usize) {
    drop(Vec::from_raw_parts(ptr, 0, size.max(1)));
}

#[no_mangle]
pub unsafe extern "C" fn load_roads(ptr: *const u8, len: usize) -> u32 {
    w().load_roads(core::slice::from_raw_parts(ptr, len)) as u32
}

#[no_mangle]
pub unsafe extern "C" fn load_colliders(ptr: *const u8, len: usize) -> u32 {
    w().load_colliders(core::slice::from_raw_parts(ptr, len)) as u32
}

#[no_mangle]
pub extern "C" fn init(seed: u32, traffic: u32) {
    w().init(seed, traffic as usize);
}

#[no_mangle]
pub extern "C" fn spawn(x: f32, z: f32, heading_deg: f32) {
    let w = w();
    w.spawn(x, z, heading_deg.to_radians());
    w.write_out(); // the state buffer is valid before the first step
}

#[no_mangle]
pub extern "C" fn set_traffic(n: u32) {
    w().traffic_target = (n as usize).min(MAX_NPC);
}

#[no_mangle]
pub extern "C" fn set_dest(x: f32, z: f32) {
    let w = w();
    w.set_dest(Some((x, z)));
    w.write_out();
}

#[no_mangle]
pub extern "C" fn clear_dest() {
    let w = w();
    w.set_dest(None);
    w.write_out();
}

#[no_mangle]
pub extern "C" fn command(code: u32, arg: f32) -> u32 {
    let w = w();
    let r = w.command(code, arg);
    w.write_out(); // reflect lights / signal / mode changes even while paused
    r
}

/// steer: −1..1 (left negative … right positive), NaN = hands off. brake 0..1.
#[no_mangle]
pub extern "C" fn set_override(steer: f32, brake: f32) {
    let w = w();
    w.ov_steer = if steer.is_nan() { None } else { Some(steer.clamp(-1.0, 1.0)) };
    w.ov_brake = if brake > 0.0 { brake.min(1.0) } else { 0.0 }; // NaN → released
}

#[no_mangle]
pub extern "C" fn step(dt: f32) {
    w().step(dt.clamp(0.0, 0.05));
}

#[no_mangle]
pub extern "C" fn state_ptr() -> *const f32 {
    w().state.as_ptr()
}

#[no_mangle]
pub extern "C" fn events_ptr() -> *const f32 {
    w().events_out.as_ptr()
}

/// Moves pending events to the output buffer; returns how many (4 f32 each).
#[no_mangle]
pub extern "C" fn drain_events() -> u32 {
    let w = w();
    w.events_out.clear();
    w.events_out.append(&mut w.events);
    (w.events_out.len() / 4) as u32
}

#[no_mangle]
pub extern "C" fn npc_ptr() -> *const f32 {
    w().npc_out.as_ptr()
}

/// Number of NPC instances written by the last step (24 f32 each, sorted by type).
#[no_mangle]
pub extern "C" fn npc_count() -> u32 {
    (w().npc_out.len() / NPC_STRIDE) as u32
}

/// Number of NPC vehicle kinds (length of the npc_type_counts array).
#[no_mangle]
pub extern "C" fn npc_type_count() -> u32 {
    NPC_TYPES as u32
}

#[no_mangle]
pub extern "C" fn npc_type_counts_ptr() -> *const u32 {
    w().npc_type_counts.as_ptr()
}

/// Registers a traffic-signal head (prop) facing `heading_deg`; returns its index.
#[no_mangle]
pub extern "C" fn add_signal_prop(node: u32, heading_deg: f32) -> u32 {
    w().add_signal_prop(node, heading_deg.to_radians())
}

#[no_mangle]
pub extern "C" fn signal_states_ptr() -> *const u8 {
    w().signal_states.as_ptr()
}

/// Pedestrians: PED_STRIDE floats each (x, z, tx, tz, walk phase, speed, variant, mode).
#[no_mangle]
pub extern "C" fn ped_ptr() -> *const f32 {
    w().ped_out.as_ptr()
}

#[no_mangle]
pub extern "C" fn ped_count() -> u32 {
    (w().ped_out.len() / PED_STRIDE) as u32
}

#[no_mangle]
pub extern "C" fn set_peds(n: u32) {
    w().ped_target = (n as usize).min(MAX_PED);
}

/// Debug: knock the nearest car loose as if hit at `speed` m/s (returns its index or -1).
#[no_mangle]
pub extern "C" fn debug_knock(speed: f32) -> i32 {
    w().debug_knock(speed)
}

/// Pedestrian lamp per signal prop (same order): 0 none, 1 walk, 2 walk flashing, 3 stop.
#[no_mangle]
pub extern "C" fn ped_states_ptr() -> *const u8 {
    w().ped_states.as_ptr()
}

#[no_mangle]
pub extern "C" fn node_count() -> u32 {
    w().nodes.len() as u32
}

#[no_mangle]
pub extern "C" fn edge_count() -> u32 {
    w().edges.len() as u32
}
