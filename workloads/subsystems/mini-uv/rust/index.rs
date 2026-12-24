use super::semver::{Interval, Version};

#[derive(Clone, Copy)]
pub(super) struct Span {
    pub start: usize,
    pub end: usize,
}

impl Span {
    pub fn get(self, input: &[u8]) -> &[u8] {
        &input[self.start..self.end]
    }
}

#[derive(Clone, Copy)]
pub(super) struct Edge {
    name: Span,
    req: Span,
    pub pkg: usize,
    pub allowed: u64,
}

pub(super) struct Release {
    pub text: Span,
    version: Version,
    pub edges: Span,
}

pub(super) struct Package {
    pub name: Span,
    pub releases: Span,
}

impl Package {
    // Bit zero means "not installed"; each following bit is a stable release.
    pub fn universe(&self) -> u64 {
        (2u64 << (self.releases.end - self.releases.start)) - 1
    }
}

pub(super) struct Project {
    pub name: Span,
    pub version: Span,
    pub edges: Span,
}

pub(super) struct Index {
    pub packages: Vec<Package>,
    pub releases: Vec<Release>,
    pub edges: Vec<Edge>,
    pub projects: Vec<Project>,
}

struct Reader<'a> {
    input: &'a [u8],
    pos: usize,
}

impl Reader<'_> {
    fn eat(&mut self, want: u8) -> bool {
        if self.input.get(self.pos) == Some(&want) {
            self.pos += 1;
            true
        } else {
            false
        }
    }

    fn need(&mut self, want: u8) -> Result<(), ()> {
        if self.eat(want) {
            Ok(())
        } else {
            Err(())
        }
    }

    fn token(&mut self, valid: impl Fn(u8) -> bool) -> Result<Span, ()> {
        self.need(b'"')?;
        let start = self.pos;
        while let Some(&b) = self.input.get(self.pos) {
            if b == b'"' {
                break;
            }
            if !valid(b) {
                return Err(());
            }
            self.pos += 1;
        }
        let end = self.pos;
        if start == end {
            return Err(());
        }
        self.need(b'"')?;
        Ok(Span { start, end })
    }

    fn name(&mut self) -> Result<Span, ()> {
        self.token(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
    }

    fn text(&mut self) -> Result<Span, ()> {
        self.token(|c| (33..=126).contains(&c) && c != b'\\')
    }

    fn dependencies(&mut self, db: &mut Index, owner: Option<Span>) -> Result<Span, ()> {
        let start = db.edges.len();
        self.need(b'[')?;
        while !self.eat(b']') {
            if db.edges.len() > start {
                self.need(b',')?;
            }
            self.need(b'[')?;
            let name = self.name()?;
            if owner.is_some_and(|o| o.get(self.input) == name.get(self.input))
                || (db.edges.len() > start
                    && db.edges.last().ok_or(())?.name.get(self.input) >= name.get(self.input))
            {
                return Err(());
            }
            self.need(b',')?;
            let req = self.text()?;
            self.need(b']')?;
            db.edges.push(Edge {
                name,
                req,
                pkg: 0,
                allowed: 0,
            });
        }
        Ok(Span {
            start,
            end: db.edges.len(),
        })
    }

    fn package(&mut self, db: &mut Index) -> Result<(), ()> {
        self.need(b'[')?;
        let name = self.name()?;
        if db
            .packages
            .last()
            .is_some_and(|p| p.name.get(self.input) >= name.get(self.input))
        {
            return Err(());
        }
        self.need(b',')?;
        self.need(b'[')?;
        let start = db.releases.len();
        while !self.eat(b']') {
            if db.releases.len() - start >= 62 {
                return Err(());
            }
            if db.releases.len() > start {
                self.need(b',')?;
            }
            self.need(b'[')?;
            let text = self.text()?;
            let version = Version::parse(text.get(self.input))?;
            if db.releases.len() > start && db.releases.last().ok_or(())?.version >= version {
                return Err(());
            }
            self.need(b',')?;
            let edges = self.dependencies(db, Some(name))?;
            self.need(b']')?;
            db.releases.push(Release {
                text,
                version,
                edges,
            });
        }
        self.need(b']')?;
        if start == db.releases.len() {
            return Err(());
        }
        let releases = Span {
            start,
            end: db.releases.len(),
        };
        db.packages.push(Package { name, releases });
        Ok(())
    }

    fn project(&mut self, db: &mut Index) -> Result<(), ()> {
        self.need(b'[')?;
        let name = self.name()?;
        self.need(b',')?;
        let version = self.text()?;
        Version::parse(version.get(self.input))?;
        self.need(b',')?;
        let edges = self.dependencies(db, None)?;
        self.need(b']')?;
        db.projects.push(Project {
            name,
            version,
            edges,
        });
        Ok(())
    }
}

impl Index {
    pub fn parse(input: &[u8]) -> Result<Self, ()> {
        let mut r = Reader { input, pos: 0 };
        r.need(b'[')?;
        r.need(b'[')?;
        let budget = input.len().min(24 << 20);
        let mut db = Self {
            packages: Vec::with_capacity(budget / 512),
            releases: Vec::with_capacity(budget / 96),
            edges: Vec::with_capacity(budget / 24),
            projects: Vec::new(),
        };
        while !r.eat(b']') {
            if !db.packages.is_empty() {
                r.need(b',')?;
            }
            r.package(&mut db)?;
        }
        r.need(b',')?;
        r.need(b'[')?;
        while !r.eat(b']') {
            if !db.projects.is_empty() {
                r.need(b',')?;
            }
            r.project(&mut db)?;
        }
        r.need(b']')?;
        if r.pos != input.len() || db.packages.is_empty() || db.projects.is_empty() {
            return Err(());
        }
        // Link forward references only after all names and versions are known.
        for edge in &mut db.edges {
            let name = edge.name.get(input);
            let mut low = 0;
            let mut high = db.packages.len();
            while low < high {
                let middle = (low + high) / 2;
                if db.packages[middle].name.get(input) < name {
                    low = middle + 1;
                } else {
                    high = middle;
                }
            }
            let p = db.packages.get(low).ok_or(())?;
            if p.name.get(input) != name {
                return Err(());
            }
            edge.pkg = low;
            let interval = Interval::parse(edge.req.get(input))?;
            for i in p.releases.start..p.releases.end {
                if interval.contains(db.releases[i].version) {
                    edge.allowed |= 2 << (i - p.releases.start);
                }
            }
        }
        Ok(db)
    }
}
