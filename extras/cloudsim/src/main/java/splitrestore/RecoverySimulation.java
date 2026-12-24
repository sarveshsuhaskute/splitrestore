package splitrestore;

import java.util.ArrayList;
import java.util.List;
import org.cloudsimplus.brokers.DatacenterBrokerSimple;
import org.cloudsimplus.cloudlets.CloudletSimple;
import org.cloudsimplus.core.CloudSimPlus;
import org.cloudsimplus.datacenters.DatacenterSimple;
import org.cloudsimplus.hosts.Host;
import org.cloudsimplus.hosts.HostSimple;
import org.cloudsimplus.resources.Pe;
import org.cloudsimplus.resources.PeSimple;
import org.cloudsimplus.schedulers.cloudlet.CloudletSchedulerSpaceShared;
import org.cloudsimplus.util.Log;
import org.cloudsimplus.vms.Vm;
import org.cloudsimplus.vms.VmSimple;

/**
 * How does recovery time change with the number of restore VMs?
 *
 * Assumptions (invented for the simulation, not measured):
 * 200 GB of backups in 400 parts of 500 MB. One VM restores 100 MB/s. The backup storage delivers at most
 * 1,000 MB/s to all VMs together. A VM needs 60 s to start. One final correctness check takes 60 s on one VM and
 * cannot be split. 1 MIPS stands for 0.1 MB/s, so one part is 5,000 million instructions.
 */
public final class RecoverySimulation {
    static final int PARTS = 400;
    static final int MB_PER_PART = 500;
    static final double VM_MB_S = 100;
    static final double STORAGE_MB_S = 1000;
    static final double BOOT_S = 60;
    static final double CHECK_S = 60;
    static final int MI_PER_MB = 10;

    public static void main(String[] args) {
        Log.setLevel(ch.qos.logback.classic.Level.OFF);
        System.out.println("vms,recovery_s,formula_s,mb_per_s_per_vm,vm_hours");
        for (int n : new int[] {1, 2, 4, 6, 8, 10, 12, 16, 24, 32}) {
            double speed = Math.min(VM_MB_S, STORAGE_MB_S / n);
            double simulated = simulate(n, speed * MI_PER_MB);
            // The same model as a formula, to check the simulation.
            double formula = BOOT_S + Math.ceil((double) PARTS / n) * MB_PER_PART / speed + CHECK_S;
            System.out.printf("%d,%.1f,%.1f,%.1f,%.2f%n", n, simulated, formula, speed, n * simulated / 3600);
        }
    }

    static double simulate(int n, double mips) {
        CloudSimPlus sim = new CloudSimPlus();
        List<Host> hosts = new ArrayList<>();
        for (int h = 0; h < 4; h++) {
            List<Pe> pes = new ArrayList<>();
            for (int p = 0; p < 8; p++) pes.add(new PeSimple(2000));
            hosts.add(new HostSimple(65_536, 100_000, 10_000_000, pes));
        }
        new DatacenterSimple(sim, hosts);
        DatacenterBrokerSimple broker = new DatacenterBrokerSimple(sim);
        List<Vm> vms = new ArrayList<>();
        for (int i = 0; i < n; i++) {
            Vm vm = new VmSimple(mips, 1);
            vm.setRam(1024).setBw(1000).setSize(10_000);
            vm.setCloudletScheduler(new CloudletSchedulerSpaceShared());
            vms.add(vm);
        }
        // setStartupDelay never returns in CloudSim Plus 8.5.7, so the VMs simply arrive when they have booted.
        broker.submitVmList(vms, BOOT_S);
        int[] left = {PARTS};
        double[] end = {0};
        for (int i = 0; i < PARTS; i++) {
            CloudletSimple part = new CloudletSimple((long) MB_PER_PART * MI_PER_MB, 1);
            part.addOnFinishListener(info -> {
                if (--left[0] == 0) { // all data is back: now one VM checks the whole app
                    CloudletSimple check = new CloudletSimple(Math.round(CHECK_S * mips), 1);
                    check.addOnFinishListener(done -> end[0] = done.getTime());
                    broker.submitCloudletList(List.of(check), vms.get(0));
                }
            });
            broker.submitCloudletList(List.of(part), vms.get(i % n));
        }
        sim.terminateAt(100_000);
        sim.start();
        if (end[0] == 0) throw new IllegalStateException("The simulation ended before the final check");
        return end[0];
    }
}
