import type { InstanceIdentity } from "../api/health";

export const productionInstance: InstanceIdentity = {
  data_dir: "C:\\Users\\ryan\\AppData\\Local\\pdpd",
  host: "127.0.0.1",
  app_port: 8776,
  db_port: 9776,
  is_production_default: true,
};

export const testInstance: InstanceIdentity = {
  data_dir: "C:\\Users\\ryan\\AppData\\Local\\pdpd-test",
  host: "127.0.0.1",
  app_port: 8777,
  db_port: 9777,
  is_production_default: false,
};
