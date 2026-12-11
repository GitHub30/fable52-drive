use umeda_sim::*;

fn grid(n: usize, block: f32, signals: bool) -> Vec<u8> {
    let mut nodes = vec![];
    for j in 0..n { for i in 0..n { nodes.push((i as f32 * block, j as f32 * block, if signals && i % 2 == 1 && j % 2 == 1 { 1u32 } else { 0 })); } }
    let mut edges = vec![];
    for j in 0..n { for i in 0..n {
        let a = j * n + i;
        if i + 1 < n { edges.push((a, a + 1)); }
        if j + 1 < n { edges.push((a, a + n)); }
    } }
    let mut d = vec![];
    let p32 = |d: &mut Vec<u8>, v: u32| d.extend_from_slice(&v.to_le_bytes());
    let pf = |d: &mut Vec<u8>, v: f32| d.extend_from_slice(&v.to_le_bytes());
    p32(&mut d, 0x5344_5255); p32(&mut d, 1);
    p32(&mut d, nodes.len() as u32); p32(&mut d, edges.len() as u32); p32(&mut d, (edges.len() * 2) as u32); p32(&mut d, 0);
    for n in &nodes { pf(&mut d, n.0); pf(&mut d, n.1); p32(&mut d, n.2); }
    for (k, e) in edges.iter().enumerate() {
        p32(&mut d, e.0 as u32); p32(&mut d, e.1 as u32); p32(&mut d, (k * 2) as u32); p32(&mut d, 2);
        pf(&mut d, 7.0); p32(&mut d, 2); p32(&mut d, 0); pf(&mut d, 40.0); p32(&mut d, 1 + (k % 3) as u32); p32(&mut d, 1);
    }
    for e in &edges { for i in [e.0, e.1] { pf(&mut d, nodes[i].0); pf(&mut d, nodes[i].1); } }
    d
}

fn run(w: &mut World, secs: f32) -> Vec<[f32; 4]> {
    let mut evs = vec![];
    let steps = (secs * 60.0) as usize;
    for _ in 0..steps {
        w.step(1.0 / 60.0);
        for c in w.events.chunks(4) { evs.push([c[0], c[1], c[2], c[3]]); }
        w.events.clear();
        assert!(w.x.is_finite() && w.z.is_finite() && w.v.is_finite());
    }
    evs
}

#[test]
fn drives_turns_and_navigates() {
    let mut w = World::new();
    assert!(w.load_roads(&grid(6, 120.0, false)));
    w.init(7, 0);
    w.spawn(130.0, 240.0, 90f32.to_radians()); // heading east on row 2
    assert!((w.z - 240.0).abs() < 4.0, "lane offset z={}", w.z);
    // left-hand traffic: heading east, left is north (−z)
    assert!(w.z < 240.0, "should keep left, z={}", w.z);
    run(&mut w, 2.0);
    assert!(w.v.abs() < 0.01, "parked until told to start");
    assert_eq!(w.command(1, 0.0), 0);
    run(&mut w, 8.0);
    assert!(w.v > 6.0, "v={}", w.v);
    assert!((w.z - 238.25).abs() < 0.6, "tracks lane: z={}", w.z);
    assert_eq!(w.command(7, 0.0), 0); // turn left → north
    let ev = run(&mut w, 25.0);
    assert!(ev.iter().any(|e| e[0] == EV_TURN_DONE && e[1] == 1.0), "turn done event");
    let h = w.psi.to_degrees();
    assert!(h.abs() < 12.0, "heading north after left turn: {h}");
    assert!(w.z < 230.0);
    // navigation
    w.set_dest(Some((480.0, 600.0)));
    assert_eq!(w.command(16, 1.0), 0);
    let ev = run(&mut w, 200.0);
    assert!(ev.iter().any(|e| e[0] == EV_ARRIVED), "arrived; pos {} {} mode {:?}", w.x, w.z, w.mode);
    assert!(!ev.iter().any(|e| e[0] == EV_COLLISION));
}

#[test]
fn stops_for_red_and_needs_direction_at_t_junction() {
    let mut w = World::new();
    assert!(w.load_roads(&grid(4, 150.0, true)));
    w.init(3, 30);
    w.stress = 0.0;
    w.spawn(20.0, 150.0, 90f32.to_radians());
    w.command(1, 0.0);
    let mut red_runs = 0;
    let mut need = false;
    for _ in 0..40 {
        for e in run(&mut w, 5.0) {
            if e[0] == EV_RED_RUN { red_runs += 1; }
            if e[0] == EV_NEED_DIR { need = true; }
        }
        if need { break; }
    }
    assert!(need, "asks for direction at the T-junction at the map edge; pos {} {}", w.x, w.z);
    assert!(red_runs <= 1, "red runs {red_runs}");
    assert!(w.npc_out.len() / NPC_STRIDE > 5, "traffic spawned: {}", w.npc_out.len() / NPC_STRIDE);
    assert_eq!(w.command(8, 0.0), 0);
    w.command(1, 0.0);
    let ev = run(&mut w, 20.0);
    assert!(ev.iter().any(|e| e[0] == EV_TURN_DONE && e[1] == 2.0));
    // too fast for a U-turn
    // (traffic ahead can hold the car back for a moment: wait until it is clearly above U-turn speed)
    for _ in 0..60 { if w.v > 9.0 { break; } run(&mut w, 0.5); }
    assert_eq!(w.command(10, 0.0), 5);
    // emergency stop
    w.command(3, 0.0);
    run(&mut w, 4.0);
    assert!(w.v.abs() < 0.05);
    // narrow road (7 m): three-point turn reverses the heading
    let h0 = w.psi;
    assert_eq!(w.command(10, 0.0), 0);
    let ev = run(&mut w, 8.0);
    assert!(ev.iter().any(|e| e[0] == EV_TURN_DONE && e[1] == 4.0), "k-turn done");
    let dh = (w.psi - h0).abs().to_degrees();
    assert!((dh - 180.0).abs() < 25.0 || (dh - 180.0).abs() > 335.0, "heading reversed: {dh}");
    w.command(3, 0.0);
    run(&mut w, 4.0);
    w.command(12, 5.0);
    let ev = run(&mut w, 6.0);
    assert!(w.mode == Mode::Hold, "mode {:?} ev {:?} {}", w.mode, ev, w.dbg());
}

#[test]
fn arrival_needs_driving_and_handbrake_stops_reverse() {
    let mut w = World::new();
    assert!(w.load_roads(&grid(4, 120.0, false)));
    w.init(5, 0);
    w.spawn(60.0, 120.0, 90f32.to_radians());
    run(&mut w, 1.0);
    // re-selecting a destination right next to the parked car must not pay the arrival bonus again and again
    for _ in 0..3 {
        w.set_dest(Some((w.x + 15.0, w.z)));
        run(&mut w, 1.0);
    }
    assert_eq!(w.score, 0.0);
    // ... but driving there and stopping still counts
    w.set_dest(Some((w.x + 150.0, w.z)));
    assert_eq!(w.command(16, 1.0), 0);
    let mut arrived = false;
    for _ in 0..60 {
        if run(&mut w, 1.0).iter().any(|e| e[0] == EV_ARRIVED) { arrived = true; break; }
    }
    assert!(arrived, "arrival after driving; {}", w.dbg());
    assert!(w.score >= 500.0, "arrival bonus after driving: {}", w.score);
    // handbrake while reversing brings the car to a stop
    w.command(3, 0.0);
    run(&mut w, 3.0);
    assert_eq!(w.command(12, 20.0), 0);
    run(&mut w, 1.5);
    assert!(w.v < -0.5, "reversing: v={}", w.v);
    w.ov_brake = 1.0;
    run(&mut w, 1.0);
    assert!(w.v.abs() < 0.05, "handbrake ignored while reversing: v={}", w.v);
    w.ov_brake = 0.0;
    // a non-finite time step must not poison the state
    w.step(f32::NAN);
    assert!(w.x.is_finite() && w.time.is_finite());
}

#[test]
fn traffic_kinds() {
    let mut w = World::new();
    assert!(w.load_roads(&grid(6, 150.0, true)));
    w.init(11, 60);
    w.spawn(20.0, 150.0, 90f32.to_radians());
    let mut seen = [0u32; NPC_TYPES];
    for _ in 0..40 {
        run(&mut w, 3.0);
        let n = w.npc_out.len() / NPC_STRIDE;
        assert_eq!(w.npc_type_counts.iter().sum::<u32>() as usize, n);
        let mut last = 0.0;
        for i in 0..n {
            let o = &w.npc_out[i * NPC_STRIDE..(i + 1) * NPC_STRIDE];
            assert!(o[23] >= last, "instances grouped by kind");
            last = o[23];
            let st = ((o[19] - NPC_TINT_ALPHA) * 50.0).round();
            assert!((o[19] - NPC_TINT_ALPHA - st * 0.02).abs() < 1e-4 && (0.0..=7.0).contains(&st), "tint.a packs braking + indicator: {}", o[19]);
            assert_eq!(st as u32 & 1, o[20] as u32, "braking bit");
            assert_eq!(st as u32 >> 1, o[21] as u32, "indicator bits");
            seen[o[23] as usize] += 1;
            if o[23] as u32 >= NPC_POLICE {
                assert_eq!(&o[16..19], &[1.0, 1.0, 1.0], "emergency vehicles are untinted");
            }
        }
        let c = &w.npc_type_counts;
        assert!(c[NPC_POLICE as usize] as usize <= NPC_MAX_POLICE, "{c:?}");
        assert!((c[NPC_FIRETRUCK as usize] + c[NPC_ST162 as usize]) as usize <= NPC_MAX_FIRE, "{c:?}");
    }
    let kinds = seen.iter().filter(|&&c| c > 0).count();
    assert!(kinds >= 6, "traffic mix {seen:?}");
    assert!(seen[NPC_TAXI as usize] > 0 && seen[NPC_HYBRID as usize] > 0, "{seen:?}");
    assert!((3..8).any(|t| t != 4 && seen[t] > 0), "some buses / trucks: {seen:?}");
    assert!(World::veh_len(NPC_TRUCK_L) > 11.0 && World::veh_len(NPC_KEI) < 3.5);
}

#[test]
fn knocked_car_flies_and_settles() {
    let mut w = World::new();
    assert!(w.load_roads(&grid(6, 120.0, true)));
    w.init(3, 30);
    w.spawn(130.0, 240.0, 90f32.to_radians());
    w.command(1, 0.0);
    run(&mut w, 20.0);
    let mut k = -1;
    for _ in 0..40 { k = w.debug_knock(14.0); if k >= 0 { break; } run(&mut w, 2.0); }
    assert!(k >= 0, "a car nearby");
    assert_eq!(w.flying_count(), 1);
    // airborne right after the hit
    let mut top = 0.0f32;
    for _ in 0..60 { w.step(1.0 / 60.0); w.write_out(); top = top.max(max_lift(&w)); }
    assert!(top > 1.0, "lifted {top}");
    run(&mut w, 12.0);
    w.write_out();
    assert!(max_lift(&w) < 2.5, "back on the ground: {}", max_lift(&w));
}

fn max_lift(w: &World) -> f32 {
    w.npc_out.chunks(24).map(|c| c[13]).fold(0.0, f32::max)
}

#[test]
fn pedestrians_walk_and_cross_on_walk() {
    let mut w = World::new();
    assert!(w.load_roads(&grid(6, 120.0, true)));
    w.init(5, 20);
    w.spawn(130.0, 240.0, 90f32.to_radians());
    let mut crossed = 0;
    let mut max_n = 0;
    for _ in 0..(240 * 60) {
        w.step(1.0 / 60.0);
        w.events.clear();
        let n = w.ped_out.len() / PED_STRIDE;
        max_n = max_n.max(n);
        for c in w.ped_out.chunks(PED_STRIDE) {
            assert!(c[0].is_finite() && c[1].is_finite());
            if c[7] == 2.0 { crossed += 1; }
        }
    }
    assert!(max_n >= 30, "pedestrians spawned: {max_n}");
    assert!(crossed > 0, "someone crossed");
}
