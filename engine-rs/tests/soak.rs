use umeda_sim::*;
use std::fs;

#[test]
fn soak_real_map() {
    let roads = match fs::read("../web/assets/map/roads.bin") { Ok(d) => d, Err(_) => return };
    let col = fs::read("../web/assets/map/colliders.bin").unwrap_or_default();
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
            assert!(w.x.abs() < 1200.0 && w.z.abs() < 1200.0, "left the map: {} {}", w.x, w.z);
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
    }
}
