-- ============================================================
-- 系统账号与公告模块建表脚本（V2 增量，幂等）
-- 与 init_db.sql 分开：init_db.sql 含大量 DROP TABLE，
-- 重跑会清空业务数据，本脚本只用 CREATE TABLE IF NOT EXISTS，
-- 可在已有库上安全重复执行。
-- 由 scripts/06_setup_auth.py 调用（也可 mysql 手工执行）。
-- ============================================================

-- 系统用户（登录 / 登出）
CREATE TABLE IF NOT EXISTS sys_user (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(50) NOT NULL UNIQUE COMMENT '登录名',
  password_hash VARCHAR(255) NOT NULL COMMENT 'werkzeug 哈希，禁止明文',
  display_name VARCHAR(50) COMMENT '展示名',
  role VARCHAR(20) NOT NULL DEFAULT 'admin' COMMENT 'admin=管理员 viewer=只读',
  status TINYINT NOT NULL DEFAULT 1 COMMENT '1 启用 0 禁用',
  last_login DATETIME NULL,
  login_count INT NOT NULL DEFAULT 0,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='系统用户';

-- 登录日志（安全审计 / 答辩演示项）
CREATE TABLE IF NOT EXISTS sys_login_log (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(50),
  ip VARCHAR(64),
  user_agent VARCHAR(255),
  success TINYINT NOT NULL DEFAULT 1,
  msg VARCHAR(100),
  login_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_user_time (username, login_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='登录日志';

-- 系统公告（类似天气预报条：常驻轮播 + 公告中心）
CREATE TABLE IF NOT EXISTS sys_notice (
  id INT AUTO_INCREMENT PRIMARY KEY,
  title VARCHAR(120) NOT NULL,
  content TEXT NOT NULL,
  level VARCHAR(20) NOT NULL DEFAULT 'info'
    COMMENT 'info 通知 / success 达标 / warn 提醒 / urgent 预警',
  city VARCHAR(50) DEFAULT NULL COMMENT '关联城市，NULL=全国',
  is_top TINYINT NOT NULL DEFAULT 0 COMMENT '1 置顶',
  status TINYINT NOT NULL DEFAULT 1 COMMENT '1 已发布 0 已下线',
  publish_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  expire_time DATETIME DEFAULT NULL COMMENT 'NULL=永不过期',
  publisher VARCHAR(50),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX idx_status_pub (status, is_top, publish_time),
  INDEX idx_city (city)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='系统公告';
