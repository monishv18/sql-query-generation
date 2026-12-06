-- HR / employees sample schema

CREATE TABLE departments (
    department_id   INTEGER PRIMARY KEY,
    department_name TEXT NOT NULL UNIQUE,
    location        TEXT
);

CREATE TABLE employees (
    employee_id     INTEGER PRIMARY KEY,
    first_name      TEXT NOT NULL,
    last_name       TEXT NOT NULL,
    email           TEXT UNIQUE NOT NULL,
    hire_date       DATE NOT NULL,
    job_title       TEXT NOT NULL,
    salary          DECIMAL(12, 2) NOT NULL,
    department_id   INTEGER REFERENCES departments(department_id),
    manager_id      INTEGER REFERENCES employees(employee_id)
);

CREATE TABLE projects (
    project_id      INTEGER PRIMARY KEY,
    project_name    TEXT NOT NULL,
    start_date      DATE,
    end_date        DATE,
    budget          DECIMAL(14, 2),
    department_id   INTEGER REFERENCES departments(department_id)
);

CREATE TABLE employee_projects (
    employee_id     INTEGER NOT NULL REFERENCES employees(employee_id),
    project_id      INTEGER NOT NULL REFERENCES projects(project_id),
    role            TEXT,
    hours_allocated INTEGER,
    PRIMARY KEY (employee_id, project_id)
);

/*
Relationships:
- departments 1---* employees
- employees.manager_id self-reference
- departments 1---* projects
- employees *---* projects via employee_projects
*/
