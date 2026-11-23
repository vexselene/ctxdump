namespace ns {
class Foo : public Base {
public:
    Foo(int a) : x_(a), y_(0) {
        init();
        reset();
    }
    int get() const { return x_; }
    static int make();
    Foo() = default;
private:
    int x_;
    /** Internal. */
    void helper() {
        x_++;
        x_--;
    }
protected:
    int y_;
};
struct S {
    int a;
    void m() {
        a = 1;
        a = 2;
    }
};
template <typename T>
static T twice(T v) {
    T r = v + v;
    return r;
}
template <typename T>
class Box {
    T v;
public:
    T& get() { return v; }
    template <typename U> void conv(U u) {
        v = u;
        v = v;
    }
};
namespace {
int hidden() {
    int z = 1;
    return z;
}
}
}
int ns::Foo::make() {
    int q = 2;
    return q;
}