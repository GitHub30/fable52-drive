use umeda_sim::*;
use std::fs;

/// The building colliders of the whole map: the old single colliders.bin, or every streaming tile's
/// tiles/col_*.bin.gz merged into one COLU blob (gzip -dc), as the engine does for the tiles it has loaded.
fn colliders() -> Vec<u8> {
    if let Ok(d) = fs::read("../web/assets/map/colliders.bin") { return d; }
    let Ok(dir) = fs::read_dir("../web/assets/map/tiles") else { return vec![] };
    let (mut recs, mut pts, mut nc, mut np) = (vec![], vec![], 0u32, 0u32);
    for e in dir.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        if !(name.starts_with("col_") && name.ends_with(".bin.gz")) { continue; }
        let out = std::process::Command::new("gzip").arg("-dc").arg(e.path()).output().expect("gzip");
        let d = out.stdout;
        let rd = |o: usize| u32::from_le_bytes([d[o], d[o + 1], d[o + 2], d[o + 3]]);
        let (c, n) = (rd(8), rd(12));
        for k in 0..c as usize {
            let o = 16 + k * 28;
            recs.extend_from_slice(&(rd(o) + np).to_le_bytes());
            recs.extend_from_slice(&d[o + 4..o + 28]);
        }
        let po = 16 + c as usize * 28;
        pts.extend_from_slice(&d[po..po + n as usize * 8]);
        nc += c; np += n;
    }
    if nc == 0 { return vec![]; }
    let mut v = vec![];
    for x in [0x4C4F_4355u32, 2, nc, np] { v.extend_from_slice(&x.to_le_bytes()); }
    v.extend(recs); v.extend(pts);
    v
}

#[test]
fn soak_real_map() {
    let roads = match fs::read("../web/assets/map/roads.bin") { Ok(d) => d, Err(_) => return };
    let col = colliders();
    for seed in 1..=6u32 {
        let mut w = World::new();
        assert!(w.load_roads(&roads));
        if !col.is_empty() { assert!(w.load_colliders(&col)); }
        w.init(seed * 7919, 50);
        w.spawn(51.8, 177.0, 239f32.to_radians());
        w.command(1, 0.0);
        let mut rng = seed.wrapping_mul(2654435761);
        let mut next = || { rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5; rng };
        let (mut col_b, mut col_c, mut red, mut need, mut stalled, mut turns, mut wrong) = (0, 0, 0, 0, 0, 0, 0);
        let mut still = 0.0f32; let mut max_still = 0.0f32;
        let mut dist = 0.0f32; let (mut lx, mut lz) = (w.x, w.z);
        for step in 0..(60 * 60 * 20) {
            w.step(1.0 / 60.0);
            assert!(w.x.is_finite() && w.z.is_finite() && w.v.is_finite() && w.psi.is_finite(), "NaN at step {step}");
            assert!(w.x > -1500.0 && w.x < 3700.0 && w.z > -4000.0 && w.z < 6750.0, "left the map: {} {}", w.x, w.z);
            let evs: Vec<f32> = w.events.drain(..).collect();
            for c in evs.chunks(4) {
                match c[0] as u32 {
                    1 => { if c[2] <= 0.5 && col_b < 4 && seed <= 2 { println!("HIT sev {:.2}: {}", c[1], w.dbg()); } if c[2] > 0.5 { col_c += 1 } else { col_b += 1 }; w.command(12, 4.0); }
                    4 => { red += 1; if red <= 4 && seed <= 2 { println!("REDRUN: {}", w.dbg()); } }
                    3 => { if seed <= 2 && red < 4 { println!("  red_ahead d {:.0} noticed {}", c[1], c[2]); } }
                    7 => turns += 1,
                    11 => wrong += 1,
                    12 => { stalled += 1; w.command(1, 0.0); }
                    13 => { need += 1; let c = 7 + next() % 2; w.command(c, 0.0); w.command(1, 0.0); }
                    _ => {}
                }
            }
            w.events.clear();
            if step % 600 == 0 { let c = [7, 8, 9, 9, 1, 1][(next() % 6) as usize]; w.command(c, 0.0); w.command(1, 0.0); }
            if w.mode == Mode::Hold && w.v.abs() < 0.1 { w.command(1, 0.0); }
            dist += ((w.x - lx).powi(2) + (w.z - lz).powi(2)).sqrt(); lx = w.x; lz = w.z;
            if w.v.abs() < 0.1 { still += 1.0 / 60.0; max_still = max_still.max(still); } else { still = 0.0; }
            if (still - 90.0).abs() < 0.009 { println!("STUCK seed {seed} t {:.0}: {}\n   {}", step as f32 / 60.0, w.dbg(), w.dbg_near()); }
        }
        println!("seed {seed}: dist {:.0} m, building hits {col_b}, car hits {col_c}, red runs {red}, need_dir {need}, stalled {stalled}, turns {turns}, wrong {wrong}, max still {:.0}s, npcs {}", dist, max_still, w.npc_out.len() / NPC_STRIDE);
        assert!(dist > 2500.0, "barely moved: {dist}");
        assert!(max_still < 150.0, "stuck for {max_still:.0} s (traffic deadlock?)");
    }
}

/// Cars are solid: no NPC drives through another NPC or the player car (the old "ghost" pass-through is gone).
#[test]
fn traffic_is_solid() {
    let roads = match fs::read("../web/assets/map/roads.bin") { Ok(d) => d, Err(_) => return };
    let col = colliders();
    fn seg(ax: f32, az: f32, tx: f32, tz: f32, h: f32, bx: f32, bz: f32, ux: f32, uz: f32, g: f32) -> f32 {
        // brute-force closest distance between two segments (fine sampling is plenty for a test)
        let mut best = f32::MAX;
        for i in 0..=24 {
            let s = -h + 2.0 * h * i as f32 / 24.0;
            for j in 0..=24 {
                let t = -g + 2.0 * g * j as f32 / 24.0;
                let d = ((ax + tx * s) - (bx + ux * t)).hypot((az + tz * s) - (bz + uz * t));
                best = best.min(d);
            }
        }
        best
    }
    for seed in 1..=3u32 {
        let mut w = World::new();
        assert!(w.load_roads(&roads));
        if !col.is_empty() { assert!(w.load_colliders(&col)); }
        w.init(seed * 104729, 90);
        w.spawn(51.8, 177.0, 239f32.to_radians());
        w.command(1, 0.0);
        let (mut worst, mut bad, mut worst_p, mut checks) = (0.0f32, 0, 0.0f32, 0);
        for step in 0..(60 * 60 * 6) {
            w.step(1.0 / 60.0);
            let evs: Vec<f32> = w.events.drain(..).collect();
            for c in evs.chunks(4) {
                match c[0] as u32 {
                    1 => { w.command(12, 4.0); }
                    12 | 13 => { w.command(7 + (step % 2) as u32, 0.0); w.command(1, 0.0); }
                    _ => {}
                }
            }
            if step % 600 == 0 { w.command(1, 0.0); }
            if w.mode == Mode::Hold && w.v.abs() < 0.1 { w.command(1, 0.0); }
            if step % 20 != 0 { continue; }
            let o = &w.npc_out;
            let n = o.len() / NPC_STRIDE;
            // cars knocked loose in crashes (speed slot -1) are free bodies, not traffic
            let cars: Vec<(f32, f32, f32, f32, f32, f32)> = (0..n).filter(|&i| o[i * NPC_STRIDE + 22] >= 0.0).map(|i| {
                let b = &o[i * NPC_STRIDE..];
                let t = b[23] as u32;
                let r = World::veh_half_w(t);
                (b[12], b[14], b[8], b[10], World::veh_len(t) * 0.5 - r, r)
            }).collect();
            for a in 0..cars.len() {
                let c = cars[a];
                for d in cars.iter().skip(a + 1) {
                    if (c.0 - d.0).hypot(c.1 - d.1) > c.4 + c.5 + d.4 + d.5 { continue; }
                    checks += 1;
                    let pen = c.5 + d.5 - seg(c.0, c.1, c.2, c.3, c.4, d.0, d.1, d.2, d.3, d.4);
                    worst = worst.max(pen);
                    // 0.25 m like the player check: two cars stopped nose-to-flank at a merge read ~0.2 m in this capsule model
                    if pen > 0.25 { bad += 1; if bad <= 3 { println!("  overlap {pen:.2} at ({:.0},{:.0}) dirs ({:.2},{:.2}) ({:.2},{:.2})", c.0, c.1, c.2, c.3, d.2, d.3); } }
                }
                let (px, pz, ptx, ptz) = (w.x, w.z, w.psi.sin(), -w.psi.cos());
                if (c.0 - px).hypot(c.1 - pz) < c.4 + c.5 + 2.2 {
                    let pen = c.5 + 0.92 - seg(c.0, c.1, c.2, c.3, c.4, px, pz, ptx, ptz, 1.38);
                    worst_p = worst_p.max(pen);
                }
            }
        }
        println!("seed {seed}: npc-npc worst overlap {worst:.2} m ({bad} samples > 0.25 m of {checks} close pairs), player worst {worst_p:.2} m, npcs {}", w.npc_out.len() / NPC_STRIDE);
        assert!(bad == 0, "NPCs overlapped {bad} times (worst {worst:.2} m)");
        assert!(worst_p < 0.25, "NPC overlapped the player car by {worst_p:.2} m");
    }
}
